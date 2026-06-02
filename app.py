import os
import sqlite3
from flask import Flask, render_template, request, jsonify, send_from_directory, redirect, url_for
from werkzeug.utils import secure_filename
from datetime import datetime

app = Flask(__name__)

UPLOAD_FOLDER = 'uploads'
DATABASE = 'inspection_app.db'
app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER
app.config['MAX_CONTENT_LENGTH'] = 32 * 1024 * 1024 

os.makedirs(UPLOAD_FOLDER, exist_ok=True)

def get_db_connection():
    conn = sqlite3.connect(DATABASE)
    # CRUCIAL: Aktifkan pragma foreign keys agar ON DELETE CASCADE bekerja di SQLite
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    conn = get_db_connection()
    cursor = conn.cursor()
    
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS drawings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            filename TEXT NOT NULL,
            uploaded_at TEXT NOT NULL
        )
    ''')
    
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS tasks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            drawing_id INTEGER NOT NULL,
            marker_number INTEGER NOT NULL,
            title TEXT NOT NULL,
            category TEXT NOT NULL,
            status TEXT DEFAULT 'Open',
            x REAL NOT NULL,
            y REAL NOT NULL,
            created_at TEXT NOT NULL,
            FOREIGN KEY (drawing_id) REFERENCES drawings (id) ON DELETE CASCADE
        )
    ''')

    cursor.execute('''
        CREATE TABLE IF NOT EXISTS task_messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            task_id INTEGER NOT NULL,
            message_text TEXT,
            created_at TEXT NOT NULL,
            FOREIGN KEY (task_id) REFERENCES tasks (id) ON DELETE CASCADE
        )
    ''')

    cursor.execute('''
        CREATE TABLE IF NOT EXISTS message_photos (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            message_id INTEGER NOT NULL,
            filename TEXT NOT NULL,
            FOREIGN KEY (message_id) REFERENCES task_messages (id) ON DELETE CASCADE
        )
    ''')
    conn.commit()
    conn.close()

init_db()

@app.route('/uploads/<filename>')
def uploaded_file(filename):
    return send_from_directory(app.config['UPLOAD_FOLDER'], filename)

@app.route('/')
def index():
    conn = get_db_connection()
    drawings = conn.execute('SELECT * FROM drawings ORDER BY id DESC').fetchall()
    
    active_drawing_id = request.args.get('drawing_id', type=int)
    if not active_drawing_id and drawings:
        active_drawing_id = drawings[0]['id']
        
    active_drawing = None
    if active_drawing_id:
        active_drawing = conn.execute('SELECT * FROM drawings WHERE id = ?', (active_drawing_id,)).fetchone()
        
    conn.close()
    return render_template('index.html', drawings=drawings, active_drawing=active_drawing)

@app.route('/upload_drawing', methods=['POST'])
def upload_drawing():
    file = request.files.get('drawing_file')
    drawing_name = request.form.get('drawing_name', 'Unnamed Asset Plan')
    
    if file and file.filename != '':
        filename = secure_filename(f"{int(datetime.now().timestamp())}_{file.filename}")
        file.save(os.path.join(app.config['UPLOAD_FOLDER'], filename))
        
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute(
            'INSERT INTO drawings (name, filename, uploaded_at) VALUES (?, ?, ?)',
            (drawing_name, filename, datetime.now().strftime('%Y-%m-%d %H:%M:%S'))
        )
        new_id = cursor.lastrowid
        conn.commit()
        conn.close()
        return redirect(url_for('index', drawing_id=new_id))
    return redirect(url_for('index'))

@app.route('/get_tasks/<int:drawing_id>')
def get_tasks(drawing_id):
    conn = get_db_connection()
    tasks = conn.execute('SELECT * FROM tasks WHERE drawing_id = ? ORDER BY marker_number ASC', (drawing_id,)).fetchall()
    conn.close()
    return jsonify([dict(t) for t in tasks])

@app.route('/add_task', methods=['POST'])
def add_task():
    try:
        data = request.json
        drawing_id = data.get('drawing_id')
        title = data.get('title')
        category = data.get('category')
        x = data.get('x')
        y = data.get('y')
        
        conn = get_db_connection()
        cursor = conn.cursor()
        
        res = cursor.execute('SELECT COALESCE(MAX(marker_number), 0) + 1 FROM tasks WHERE drawing_id = ?', (drawing_id,)).fetchone()
        marker_number = res[0]
        
        cursor.execute('''
            INSERT INTO tasks (drawing_id, marker_number, title, category, x, y, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        ''', (drawing_id, marker_number, title, category, x, y, datetime.now().strftime('%d/%m/%y %H:%M')))
        
        conn.commit()
        conn.close()
        return jsonify({"success": True})
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500

@app.route('/get_task_details/<int:task_id>', methods=['GET'])
def get_task_details(task_id):
    conn = get_db_connection()
    task = conn.execute('SELECT * FROM tasks WHERE id = ?', (task_id,)).fetchone()
    if not task:
        conn.close()
        return jsonify({"success": False, "error": "Task not found"}), 404
        
    messages_raw = conn.execute('SELECT * FROM task_messages WHERE task_id = ? ORDER BY id ASC', (task_id,)).fetchall()
    
    messages = []
    for msg in messages_raw:
        photos_raw = conn.execute('SELECT filename FROM message_photos WHERE message_id = ?', (msg['id'],)).fetchall()
        photos = [p['filename'] for p in photos_raw]
        messages.append({
            "id": msg['id'],
            "message_text": msg['message_text'],
            "created_at": msg['created_at'],
            "photos": photos
        })
        
    conn.close()
    return jsonify({"success": True, "task": dict(task), "messages": messages})

@app.route('/add_message', methods=['POST'])
def add_message():
    try:
        task_id = request.form.get('task_id')
        message_text = request.form.get('message_text')
        
        conn = get_db_connection()
        cursor = conn.cursor()
        
        cursor.execute('INSERT INTO task_messages (task_id, message_text, created_at) VALUES (?, ?, ?)',
                       (task_id, message_text, datetime.now().strftime('%d/%m/%y %H:%M')))
        message_id = cursor.lastrowid
        
        uploaded_photos = request.files.getlist('photos')
        for idx, photo_file in enumerate(uploaded_photos):
            if photo_file and photo_file.filename != '':
                timestamp = int(datetime.now().timestamp())
                photo_filename = secure_filename(f"msg_{message_id}_{timestamp}_{idx}_{photo_file.filename}")
                photo_file.save(os.path.join(app.config['UPLOAD_FOLDER'], photo_filename))
                cursor.execute('INSERT INTO message_photos (message_id, filename) VALUES (?, ?)', (message_id, photo_filename))
                
        conn.commit()
        conn.close()
        return jsonify({"success": True})
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500

@app.route('/delete_task/<int:task_id>', methods=['POST'])
def delete_task(task_id):
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        
        messages = cursor.execute('SELECT id FROM task_messages WHERE task_id = ?', (task_id,)).fetchall()
        for m in messages:
            photos = cursor.execute('SELECT filename FROM message_photos WHERE message_id = ?', (m['id'],)).fetchall()
            for p in photos:
                try:
                    os.remove(os.path.join(app.config['UPLOAD_FOLDER'], p['filename']))
                except:
                    pass
                    
        cursor.execute('DELETE FROM tasks WHERE id = ?', (task_id,))
        conn.commit()
        conn.close()
        return jsonify({"success": True})
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500

@app.route('/delete_message/<int:message_id>', methods=['POST'])
def delete_message(message_id):
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        
        photos = cursor.execute('SELECT filename FROM message_photos WHERE message_id = ?', (message_id,)).fetchall()
        for p in photos:
            try:
                os.remove(os.path.join(app.config['UPLOAD_FOLDER'], p['filename']))
            except:
                pass
                
        cursor.execute('DELETE FROM task_messages WHERE id = ?', (message_id,))
        conn.commit()
        conn.close()
        return jsonify({"success": True})
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500

# ENDPOINT BARU: Menghapus Denah Cetak Biru Utuh Beserta Seluruh Isinya Sampai ke File Fisik
@app.route('/delete_drawing/<int:drawing_id>', methods=['POST'])
def delete_drawing(drawing_id):
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        
        # 1. Tarik nama file blueprint denah utama untuk nanti dihapus
        drawing = cursor.execute('SELECT filename FROM drawings WHERE id = ?', (drawing_id,)).fetchone()
        if not drawing:
            conn.close()
            return jsonify({"success": False, "error": "Drawing plan tidak ditemukan"}), 404
            
        blueprint_filename = drawing['filename']
        
        # 2. Sisir semua task yang terikat di denah ini untuk menghapus file fisik foto lapangannya
        tasks = cursor.execute('SELECT id FROM tasks WHERE drawing_id = ?', (drawing_id,)).fetchall()
        for t in tasks:
            messages = cursor.execute('SELECT id FROM task_messages WHERE task_id = ?', (t['id'],)).fetchall()
            for m in messages:
                photos = cursor.execute('SELECT filename FROM message_photos WHERE message_id = ?', (m['id'],)).fetchall()
                for p in photos:
                    try:
                        os.remove(os.path.join(app.config['UPLOAD_FOLDER'], p['filename']))
                    except:
                        pass
        
        # 3. Hapus file cetak biru denah utama dari folder uploads
        try:
            os.remove(os.path.join(app.config['UPLOAD_FOLDER'], blueprint_filename))
        except:
            pass
            
        # 4. Jalankan perintah hapus di database (Cascade Delete otomatis membersihkan sisa data di tabel anak)
        cursor.execute('DELETE FROM drawings WHERE id = ?', (drawing_id,))
        conn.commit()
        conn.close()
        return jsonify({"success": True})
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500

@app.route('/get_full_report/<int:drawing_id>')
def get_full_report(drawing_id):
    conn = get_db_connection()
    tasks = conn.execute('SELECT * FROM tasks WHERE drawing_id = ? ORDER BY marker_number ASC', (drawing_id,)).fetchall()
    
    report_data = []
    for t in tasks:
        messages_raw = conn.execute('SELECT * FROM task_messages WHERE task_id = ? ORDER BY id ASC', (t['id'],)).fetchall()
        task_msgs = []
        for m in messages_raw:
            photos = conn.execute('SELECT filename FROM message_photos WHERE message_id = ?', (m['id'],)).fetchall()
            task_msgs.append({
                "text": m['message_text'],
                "time": m['created_at'],
                "photos": [p['filename'] for p in photos]
            })
        report_data.append({"info": dict(t), "timeline": task_msgs})
    conn.close()
    return jsonify(report_data)

if __name__ == '__main__':
    app.run(host='127.0.0.1', port=5000, debug=True)