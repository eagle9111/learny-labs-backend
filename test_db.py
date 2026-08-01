import sqlite3
conn = sqlite3.connect('learny_labs.db')
c = conn.cursor()
c.execute("SELECT content_type, content FROM active_board_items")
for row in c.fetchall():
    print(row)
conn.close()
