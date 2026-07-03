import sqlite3
import os
import time
from typing import List, Dict, Any
from config import settings

def get_connection() -> sqlite3.Connection:
    """
    Establece una conexión con la base de datos SQLite usando la ruta de config.py.
    Habilita el modo dict-like para que las filas se accedan por columna.
    """
    db_path = settings.clean_db_path
    
    # Asegura que el directorio exista si hay subdirectorios en la ruta
    dir_name = os.path.dirname(db_path)
    if dir_name:
        os.makedirs(dir_name, exist_ok=True)
        
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row  # Permite acceder como diccionario: row['role']
    return conn

def init_db() -> None:
    """
    Inicializa la base de datos creando la tabla de mensajes si no existe.
    Crea índices para optimizar las búsquedas por sesión y timestamp.
    """
    with get_connection() as conn:
        cursor = conn.cursor()
        
        # Tabla de mensajes histórica
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT NOT NULL,
                role TEXT NOT NULL CHECK(role IN ('user', 'assistant', 'system')),
                content TEXT NOT NULL,
                timestamp REAL NOT NULL,
                metadata TEXT -- JSON string o texto extra para guardar detalles adicionales
            )
        """)
        
        # Índices para mejorar velocidad de lectura del contexto histórico
        cursor.execute("""
            CREATE INDEX IF NOT EXISTS idx_messages_session_time 
            ON messages (session_id, timestamp)
        """)
        
        conn.commit()
    print(f"✅ Base de datos SQLite inicializada en: '{settings.clean_db_path}'")

def save_message(session_id: str, role: str, content: str, extra_metadata: str = None) -> Dict[str, Any]:
    """
    Guarda un mensaje en la base de datos SQLite.
    Inserta el rol, el contenido, la sesión y la marca de tiempo (epoch).
    Retorna el mensaje guardado en formato diccionario.
    """
    now = time.time()
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(
            """
            INSERT INTO messages (session_id, role, content, timestamp, metadata)
            VALUES (?, ?, ?, ?, ?)
            """,
            (session_id, role, content, now, extra_metadata)
        )
        conn.commit()
        last_id = cursor.lastrowid
        
    return {
        "id": last_id,
        "session_id": session_id,
        "role": role,
        "content": content,
        "timestamp": now,
        "metadata": extra_metadata
    }

def get_chat_history(session_id: str, limit: int = None) -> List[Dict[str, Any]]:
    """
    Recupera el historial de chat para una sesión dada en orden cronológico.
    Retorna una lista de diccionarios que el LLM puede digerir directamente.
    """
    if limit is None:
        limit = settings.context_limit
        
    with get_connection() as conn:
        cursor = conn.cursor()
        # Traemos los más recientes primero para respetar el límite, luego los ordenamos ascendentemente
        cursor.execute(
            """
            SELECT role, content, timestamp 
            FROM (
                SELECT role, content, timestamp 
                FROM messages 
                WHERE session_id = ? 
                ORDER BY timestamp DESC 
                LIMIT ?
            )
            ORDER BY timestamp ASC
            """,
            (session_id, limit)
        )
        rows = cursor.fetchall()
        
    return [{"role": row["role"], "content": row["content"]} for row in rows]

def clear_history(session_id: str) -> bool:
    """
    Borra todos los mensajes asociados a una sesión para reiniciar la conversación.
    """
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("DELETE FROM messages WHERE session_id = ?", (session_id,))
        conn.commit()
        changes = conn.rowcount
    return changes > 0

# Prueba diagnóstica local
if __name__ == "__main__":
    # Test rápido de funcionamiento de base de datos
    os.environ["DATABASE_PATH"] = "sqlite:///test_memory.db"
    init_db()
    
    # Guardar
    msg = save_message("test_session_1", "user", "Hola Zero!")
    print("Guardado:", msg)
    
    # Leer
    historial = get_chat_history("test_session_1")
    print("Historial:", historial)
    
    # Limpiar
    clear_history("test_session_1")
    print("Historial tras limpiar:", get_chat_history("test_session_1"))
    
    # Limpieza de archivo de test
    if os.path.exists("test_memory.db"):
        os.remove("test_memory.db")
