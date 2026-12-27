"""API Flask para la misma red XOR que usan los clientes de consola."""
import hmac
import os
import sys
import time
from collections import deque
from pathlib import Path
from threading import Lock, RLock

# El módulo `model` del demostrador clásico vive en la raíz; se fuerza su ruta
# para que `nexus/src/model.py` (PyTorch) no lo eclipse al compartir sys.path.
sys.path.insert(0, str(Path(__file__).resolve().parent))

import numpy as np
from flask import Flask, jsonify, request

from model import RedNeuronal, split_train_validation

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 1_000_000
MODEL_PATH = Path(__file__).resolve().with_name("modelo.npz")
_state_lock = RLock()
_training_lock = RLock()
MODEL_INFO = {"source": "checkpoint" if MODEL_PATH.is_file() else "untrained",
              "loaded_at": time.time(), "trained": MODEL_PATH.is_file()}
model = RedNeuronal.cargar(str(MODEL_PATH)) if MODEL_PATH.is_file() else RedNeuronal(2, 3, 1)

# Límite de tasa por IP y proceso. Configurable: API_RATE_LIMIT (por minuto).
_RATE_LOCK = Lock()
_RATE_WINDOW = 60.0
_RATE_MAX_ADDRESSES = 10_000
_RATE: dict[str, deque] = {}


def _rate_limit():
    try:
        return max(1, int(os.environ.get("API_RATE_LIMIT", "60")))
    except ValueError:
        return 60


def _rate_allowed(address):
    limit = _rate_limit()
    now = time.monotonic()
    with _RATE_LOCK:
        for key in [k for k, calls in _RATE.items() if not calls or now - calls[-1] >= _RATE_WINDOW]:
            del _RATE[key]
        calls = _RATE.setdefault(address, deque())
        while calls and now - calls[0] >= _RATE_WINDOW:
            calls.popleft()
        if len(calls) >= limit:
            return False
        if address not in _RATE and len(_RATE) >= _RATE_MAX_ADDRESSES:
            return False
        calls.append(now)
        return True


@app.before_request
def _throttle():
    if request.method != "POST":
        return None
    if not _rate_allowed(request.remote_addr or "desconocido"):
        response = jsonify({"error": "límite de solicitudes excedido; intenta más tarde"})
        response.status_code = 429
        response.headers["Retry-After"] = "60"
        return response
    return None


@app.after_request
def _headers(response):
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Cache-Control"] = "no-store"
    return response


def _json_object():
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else None


def _finite_array(value, name, ndim):
    try:
        raw = np.asarray(value, dtype=object)
        if any(isinstance(item, (bool, np.bool_)) for item in raw.flat):
            raise ValueError
        arr = np.asarray(value, dtype=np.float64)
    except (TypeError, ValueError):
        raise ValueError(f"'{name}' debe contener números") from None
    if arr.ndim != ndim or arr.size == 0 or not np.isfinite(arr).all() or np.any(np.abs(arr) > 1e6):
        raise ValueError(f"'{name}' tiene dimensiones o valores fuera de rango")
    return arr


@app.post('/predecir')
def predecir():
    data = _json_object()
    if data is None:
        return jsonify({'error': 'Se esperaba un objeto JSON'}), 400
    try:
        if 'x1' not in data or 'x2' not in data:
            raise ValueError("Se requieren 'x1' y 'x2'")
        x = _finite_array([data['x1'], data['x2']], 'entrada', 1)
    except ValueError as exc:
        return jsonify({'error': str(exc)}), 400
    with _state_lock:
        pred = float(model.forward(x.reshape(1, 2))[0, 0])
    return jsonify({'entrada': x.tolist(), 'prediccion': pred, 'redondeado': int(pred >= 0.5)})


@app.post('/predecir/lote')
def predecir_lote():
    data = _json_object()
    if data is None:
        return jsonify({'error': 'Se esperaba un objeto JSON'}), 400
    try:
        X = _finite_array(data.get('X'), 'X', 2)
        if X.shape[1] != 2 or X.shape[0] > 500:
            raise ValueError('X debe tener dos columnas y hasta 500 filas')
    except ValueError as exc:
        return jsonify({'error': str(exc)}), 400
    with _state_lock:
        values = model.forward(X).reshape(-1)
        result = {'predicciones': values.tolist(), 'redondeado': (values >= 0.5).astype(int).tolist()}
    return jsonify(result)


@app.post('/entrenar')
def entrenar():
    global model
    # La autenticación va primero: no se parsea ni valida el cuerpo sin token.
    expected = os.environ.get("API_TRAIN_TOKEN", "")
    if not expected:
        return jsonify({'error': 'entrenamiento deshabilitado: configura API_TRAIN_TOKEN'}), 503
    if not hmac.compare_digest(request.headers.get("X-API-Train-Token", ""), expected):
        return jsonify({'error': 'token de entrenamiento inválido'}), 401
    data = _json_object()
    if data is None:
        return jsonify({'error': 'Se esperaba un objeto JSON'}), 400
    try:
        X = _finite_array(data.get('X'), 'X', 2)
        y = _finite_array(data.get('y'), 'y', 1)
    except ValueError as exc:
        return jsonify({'error': str(exc)}), 400
    if X.shape[1] != 2 or X.shape[0] != y.shape[0] or X.shape[0] > 500 or not np.isin(y, [0.0, 1.0]).all():
        return jsonify({'error': 'X debe tener dos columnas, hasta 500 filas y etiquetas 0/1 por fila'}), 400
    epochs = data.get('epochs', 1000)
    if isinstance(epochs, bool) or not isinstance(epochs, int) or not 1 <= epochs <= 10_000:
        return jsonify({'error': "'epochs' debe ser un entero entre 1 y 10000"}), 400
    lr = data.get('lr', 0.1)
    if isinstance(lr, bool) or not isinstance(lr, (int, float)) or not np.isfinite(lr) or not 0 < lr <= 1:
        return jsonify({'error': "'lr' debe estar entre 0 y 1"}), 400
    validation_data = None
    split_info = None
    validation = data.get('validation')
    validation_split = data.get('validation_split')
    if validation is not None and validation_split is not None:
        return jsonify({'error': 'No combines validation con validation_split'}), 400
    if validation is not None:
        if not isinstance(validation, dict):
            return jsonify({'error': 'validation debe ser un objeto con X e y'}), 400
        try:
            val_X = _finite_array(validation.get('X'), 'validation.X', 2)
            val_y = _finite_array(validation.get('y'), 'validation.y', 1)
            if val_X.shape[1] != 2 or val_X.shape[0] != val_y.shape[0] or val_X.shape[0] > 500 or not np.isin(val_y, [0.0, 1.0]).all():
                raise ValueError('validación requiere dos columnas, hasta 500 filas y etiquetas 0/1')
            validation_data = (val_X, val_y.reshape(-1, 1))
        except ValueError as exc:
            return jsonify({'error': str(exc)}), 400
    elif validation_split is not None:
        try:
            (train_X, train_y), validation_data = split_train_validation(
                X, y.reshape(-1, 1), validation_fraction=validation_split,
                seed=data.get('seed', 42))
        except ValueError as exc:
            return jsonify({'error': str(exc)}), 400
        X, y = train_X, train_y.reshape(-1)
        split_info = {
            'method': 'seeded-random',
            'seed': data.get('seed', 42),
            'validation_fraction': float(validation_split),
            'train_samples': int(X.shape[0]),
            'validation_samples': int(validation_data[0].shape[0]),
        }
    patience = data.get('patience')
    if patience is not None and (isinstance(patience, bool) or not isinstance(patience, int)
                                 or not 1 <= patience <= epochs or validation_data is None):
        return jsonify({'error': 'patience requiere validación y debe estar entre 1 y epochs'}), 400
    if not _training_lock.acquire(blocking=False):
        return jsonify({'error': 'Ya hay un entrenamiento en curso'}), 409
    try:
        with _state_lock:
            candidate = RedNeuronal(model.W1.shape[0], model.W1.shape[1], model.W2.shape[1])
            candidate.W1, candidate.b1, candidate.W2, candidate.b2 = (
                array.copy() for array in (model.W1, model.b1, model.W2, model.b2))
        metrics = candidate.train(X, y.reshape(-1, 1), epochs=epochs, lr=float(lr),
                                  validation_data=validation_data, patience=patience)
        if not all(np.isfinite(array).all() for array in (candidate.W1, candidate.b1, candidate.W2, candidate.b2)):
            raise ValueError("El entrenamiento produjo valores no finitos")
        predictions = candidate.forward(X).reshape(-1).tolist()
        with _state_lock:
            candidate.guardar(str(MODEL_PATH))
            model = candidate
            MODEL_INFO.update(source="trained-in-process", trained=True, trained_at=time.time())
        response = {'mensaje': 'Entrenamiento exitoso', 'modelo': str(MODEL_PATH.name),
                    'predicciones': predictions, 'metricas': metrics}
        if split_info is not None:
            response['split'] = split_info
        return jsonify(response)
    except ValueError as exc:
        return jsonify({'error': str(exc)}), 400
    except OSError:
        app.logger.exception("No se pudo guardar el modelo entrenado")
        return jsonify({'error': 'No se pudo guardar el modelo'}), 500
    finally:
        _training_lock.release()


@app.get('/health')
def health():
    """Expone si el modelo servido es el checkpoint entregado o uno sin entrenar."""
    ready = bool(MODEL_INFO["trained"])
    return jsonify({'status': 'ok' if ready else 'degraded',
                    'service': 'xor-neural-network',
                    'model_ready': ready,
                    'model_source': MODEL_INFO["source"],
                    'checkpoint_present': MODEL_PATH.is_file(),
                    'model_file': MODEL_PATH.name}), 200


def dev_host():
    """Servidor de desarrollo solo en loopback; exponerlo exige NEXUS_ALLOW_PUBLIC=1."""
    host = os.environ.get("NEXUS_HOST", "127.0.0.1")
    if host.strip().lower() in ("127.0.0.1", "::1", "localhost"):
        return host
    if os.environ.get("NEXUS_ALLOW_PUBLIC") != "1":
        raise SystemExit("NEXUS_HOST no es loopback: define NEXUS_ALLOW_PUBLIC=1 si es intencional")
    return host


if __name__ == "__main__":
    app.run(host=dev_host(), port=int(os.environ.get("PORT", "8000")))
