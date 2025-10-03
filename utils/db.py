import sqlite3

DB_NAME = "database.db"

def init_db():
    conn = sqlite3.connect(DB_NAME)
    c = conn.cursor()
    c.execute('''CREATE TABLE IF NOT EXISTS chats (id INTEGER PRIMARY KEY AUTOINCREMENT, email TEXT, question TEXT, answer TEXT)''')
    conn.commit()
    conn.close()

def save_chat(email, question, answer):
    conn = sqlite3.connect(DB_NAME)
    c = conn.cursor()
    c.execute("INSERT INTO chats (email, question, answer) VALUES (?, ?, ?)", (email, question, answer))
    conn.commit()
    conn.close()
