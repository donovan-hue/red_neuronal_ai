"""Persistencia auxiliar: auditoría, conversaciones opcionales y métricas."""
from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
import uuid


def open_private_append(path):
    """Abre un archivo de texto para anexar sin exponerlo por la umask."""
    fd = os.open(os.fspath(path), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    try:
        os.fchmod(fd, 0o600)
        return os.fdopen(fd, "a", encoding="utf-8")
    except Exception:
        os.close(fd)
        raise


def connect_private_sqlite(path, **kwargs):
    """Abre SQLite sin dejar la base temporalmente con permisos de umask."""
    if os.fspath(path) not in (":memory:", b":memory:"):
        fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
        try:
            os.fchmod(fd, 0o600)
        finally:
            os.close(fd)
    return sqlite3.connect(path, **kwargs)


class AuditLog:
    """Registro de accesos y acciones administrativas con rotación simple."""

    def __init__(self, path, max_bytes=5_000_000):
        self.path = str(path)
        self.max_bytes = max_bytes
        self.lock = threading.Lock()

    def write(self, event, **fields):
        record = {"ts": round(time.time(), 3), "event": event, **fields}
        line = json.dumps(record, ensure_ascii=False)
        with self.lock:
            try:
                os.makedirs(os.path.dirname(self.path), exist_ok=True)
                if os.path.exists(self.path) and os.path.getsize(self.path) > self.max_bytes:
                    os.replace(self.path, self.path + ".1")
                    os.chmod(self.path + ".1", 0o600)
                with open_private_append(self.path) as stream:
                    stream.write(line + "\n")
            except OSError:
                return False
        return True


class ConversationStore:
    """Historial opcional por identidad; se activa con NEXUS_CONVERSATION_DB."""

    def __init__(self, path):
        parent = os.path.dirname(path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        self.c = connect_private_sqlite(path, check_same_thread=False)
        self.lock = threading.RLock()
        self.c.executescript("""
          CREATE TABLE IF NOT EXISTS messages(
            id INTEGER PRIMARY KEY, conversation_id TEXT, identity TEXT,
            role TEXT, content TEXT, t REAL);
          CREATE INDEX IF NOT EXISTS messages_conversation
            ON messages(conversation_id, id);
          CREATE INDEX IF NOT EXISTS messages_identity_conversation
            ON messages(identity, conversation_id, id);
        """)
        self.c.commit()

    def add(self, identity, conversation_id, role, content, max_messages=200):
        if role not in ("user", "assistant"):
            raise ValueError("rol inválido")
        with self.lock:
            self.c.execute("INSERT INTO messages(conversation_id, identity, role, content, t) "
                           "VALUES(?,?,?,?,?)",
                           (conversation_id, identity, role, str(content)[:8000], time.time()))
            self.c.execute(
                "DELETE FROM messages WHERE identity=? AND conversation_id=? AND id NOT IN "
                "(SELECT id FROM messages WHERE identity=? AND conversation_id=? "
                "ORDER BY id DESC LIMIT ?)",
                (identity, conversation_id, identity, conversation_id, max_messages))
            self.c.commit()

    def conversations(self, identity, limit=50):
        with self.lock:
            rows = self.c.execute(
                "SELECT conversation_id, COUNT(*), MAX(t) FROM messages WHERE identity=? "
                "GROUP BY conversation_id ORDER BY MAX(t) DESC LIMIT ?",
                (identity, int(limit))).fetchall()
        return [{"id": cid, "messages": count, "updated_at": ts} for cid, count, ts in rows]

    def messages(self, identity, conversation_id, limit=200):
        with self.lock:
            rows = self.c.execute(
                "SELECT role, content, t FROM messages WHERE identity=? AND conversation_id=? "
                "ORDER BY id LIMIT ?", (identity, conversation_id, int(limit))).fetchall()
        return [{"role": role, "content": content, "at": ts} for role, content, ts in rows]

    def delete(self, identity, conversation_id):
        with self.lock:
            cur = self.c.execute("DELETE FROM messages WHERE identity=? AND conversation_id=?",
                                 (identity, conversation_id))
            self.c.commit()
            return cur.rowcount

    def export_markdown(self, identity, conversation_id):
        lines = [f"# Conversación {conversation_id}", ""]
        for item in self.messages(identity, conversation_id):
            who = "Usuario" if item["role"] == "user" else "Sábado"
            lines.extend([f"**{who}**", "", item["content"], ""])
        return "\n".join(lines)

    def close(self):
        with self.lock:
            self.c.close()


class Metrics:
    """Contadores en memoria expuestos en formato Prometheus."""

    def __init__(self):
        self.lock = threading.Lock()
        self.counters = {}
        self.gauges = {"active_chats": 0}

    def inc(self, name, value=1, **labels):
        key = (name, tuple(sorted(labels.items())))
        with self.lock:
            self.counters[key] = self.counters.get(key, 0) + value

    def set(self, name, value, **labels):
        key = (name, tuple(sorted(labels.items())))
        with self.lock:
            self.counters[key] = value

    def gauge(self, name, value):
        with self.lock:
            self.gauges[name] = value

    def snapshot(self):
        with self.lock:
            return {"counters": {f"{name}{dict(labels) or ''}": value
                                 for (name, labels), value in self.counters.items()},
                    "gauges": dict(self.gauges)}

    def render(self):
        lines = []
        with self.lock:
            for (name, labels), value in sorted(self.counters.items()):
                label_text = ",".join(f'{k}="{v}"' for k, v in labels)
                suffix = "{" + label_text + "}" if label_text else ""
                lines.append(f"{name}{suffix} {value}")
            for name, value in sorted(self.gauges.items()):
                lines.append(f"{name} {value}")
        return "\n".join(lines) + "\n"


def new_conversation_id():
    return uuid.uuid4().hex[:16]
