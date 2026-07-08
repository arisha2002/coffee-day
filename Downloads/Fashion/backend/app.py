import os
import sqlite3
import hashlib
import secrets
import json
import base64
import requests
from datetime import datetime, timedelta
from functools import wraps
from flask import Flask, render_template, request, redirect, url_for, session, flash, jsonify, send_from_directory
from werkzeug.utils import secure_filename

app = Flask(__name__)
app.secret_key = os.environ.get('SECRET_KEY', 'outfit-rental-secret-key-2024')
app.config['MAX_CONTENT_LENGTH'] = 16 * 1024 * 1024
app.config['UPLOAD_FOLDER'] = 'static/uploads'

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, 'database.db')

ALLOWED_EXTENSIONS = {'png', 'jpg', 'jpeg', 'webp'}

def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS

def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def hash_password(password):
    return hashlib.sha256(password.encode()).hexdigest()

def init_db():
    conn = get_db()
    c = conn.cursor()

    c.executescript('''
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            email TEXT UNIQUE NOT NULL,
            password TEXT NOT NULL,
            phone TEXT,
            height REAL,
            weight REAL,
            body_shape TEXT,
            size TEXT,
            skin_tone TEXT,
            role TEXT DEFAULT 'user',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS outfits (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            category TEXT,
            color TEXT,
            size TEXT,
            occasion TEXT,
            price_per_hour REAL DEFAULT 100,
            price_per_day REAL DEFAULT 700,
            image_path TEXT,
            description TEXT,
            stock INTEGER DEFAULT 10,
            is_active INTEGER DEFAULT 1,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS orders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            outfit_id INTEGER,
            rental_type TEXT,
            duration INTEGER,
            total_price REAL,
            payment_method TEXT,
            delivery_address TEXT,
            delivery_lat REAL,
            delivery_lng REAL,
            status TEXT DEFAULT 'pending',
            agent_id INTEGER,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (user_id) REFERENCES users(id),
            FOREIGN KEY (outfit_id) REFERENCES outfits(id)
        );

        CREATE TABLE IF NOT EXISTS delivery_agents (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            vehicle_number TEXT,
            is_available INTEGER DEFAULT 1,
            current_lat REAL,
            current_lng REAL,
            total_deliveries INTEGER DEFAULT 0,
            FOREIGN KEY (user_id) REFERENCES users(id)
        );

        CREATE TABLE IF NOT EXISTS payments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            order_id INTEGER,
            user_id INTEGER,
            amount REAL,
            method TEXT,
            upi_id TEXT,
            status TEXT DEFAULT 'pending',
            transaction_id TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (order_id) REFERENCES orders(id),
            FOREIGN KEY (user_id) REFERENCES users(id)
        );

        CREATE TABLE IF NOT EXISTS tryon_results (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            outfit_id INTEGER,
            user_image TEXT,
            result_image TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (user_id) REFERENCES users(id),
            FOREIGN KEY (outfit_id) REFERENCES outfits(id)
        );
    ''')
    conn.commit()

    admin_exists = c.execute("SELECT id FROM users WHERE email = 'admin@outrental.com'").fetchone()
    if not admin_exists:
        c.execute("INSERT INTO users (name, email, password, role) VALUES (?, ?, ?, ?)",
                  ('Admin', 'admin@outrental.com', hash_password('admin123'), 'admin'))
        c.execute("INSERT INTO users (name, email, password, role, body_shape, size, skin_tone) VALUES (?, ?, ?, ?, ?, ?, ?)",
                  ('Staff Member', 'staff@outrental.com', hash_password('staff123'), 'staff', 'hourglass', 'M', 'medium'))
        c.execute("INSERT INTO users (name, email, password, role, body_shape, size, skin_tone, height, weight, phone) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                  ('Test User', 'user@outrental.com', hash_password('user123'), 'user', 'pear', 'S', 'fair', 165.0, 55.0, '9876543210'))

        agent_user_id = c.execute("INSERT INTO users (name, email, password, role) VALUES (?, ?, ?, ?)",
                  ('Delivery Agent', 'agent@outrental.com', hash_password('agent123'), 'agent')).lastrowid
        c.execute("INSERT INTO delivery_agents (user_id, vehicle_number) VALUES (?, ?)",
                  (agent_user_id, 'MH12AB1234'))

        outfits_data = [
            # SAREE (3)
            ('Elegant Red Silk Saree',      'saree',   'red',    'S,M,L,XL',      'wedding',  150, 900,  'outfits/saree_1.jpg',   'Stunning red silk saree with zari border, perfect for weddings and ceremonies', 15),
            ('Cream Kanjivaram Saree',      'saree',   'cream',  'M,L,XL',        'wedding',  130, 800,  'outfits/saree_2.jpg',   'Luxurious cream Kanjivaram saree with golden motifs, ideal for bridal wear', 16),
            ('Blue Chiffon Saree',          'saree',   'blue',   'S,M,L,XL,XXL',  'party',    110, 700,  'outfits/saree_3.jpg',   'Flowy blue chiffon saree with embroidered border, great for parties', 20),
            # LEHENGA (3)
            ('Royal Blue Lehenga Choli',    'lehenga', 'blue',   'XS,S,M,L,XL',  'wedding',  200, 1200, 'outfits/lehenga_1.jpg', 'Elegant royal blue lehenga with heavy gold embroidery and dupatta', 10),
            ('Pink Bridal Lehenga',         'lehenga', 'pink',   'S,M,L,XL',     'wedding',  250, 1400, 'outfits/lehenga_2.jpg', 'Gorgeous pink bridal lehenga with intricate thread work and mirror detailing', 8),
            ('Green Silk Lehenga',          'lehenga', 'green',  'XS,S,M,L',     'festival', 180, 1050, 'outfits/lehenga_3.jpg', 'Vibrant green silk lehenga with golden border, perfect for festive occasions', 12),
            # GOWN (3)
            ('Classic Black Evening Gown',  'gown',    'black',  'XS,S,M,L,XL,XXL','party',  180, 1000, 'outfits/gown_1.jpg',    'Timeless black evening gown with off-shoulder neckline and flared skirt', 12),
            ('White Bridal Gown',           'gown',    'white',  'XS,S,M,L',     'wedding',  280, 1600, 'outfits/gown_2.jpg',    'Pristine white bridal gown with lace bodice and cathedral train', 5),
            ('Dark Green Velvet Gown',      'gown',    'green',  'XS,S,M,L,XL',  'party',    190, 1100, 'outfits/gown_3.jpg',    'Luxurious dark green velvet ball gown with sweetheart neckline', 9),
            # DRESS (3)
            ('Gold Sequin Party Dress',     'dress',   'gold',   'XS,S,M,L',     'party',    160, 950,  'outfits/dress_1.jpg',   'Shimmering gold sequin mini dress, perfect for parties and nightouts', 8),
            ('Purple Cocktail Dress',       'dress',   'purple', 'XS,S,M,L,XL',  'party',    140, 850,  'outfits/dress_2.jpg',   'Elegant purple A-line cocktail dress with ruched detailing', 14),
            ('Red Bodycon Dress',           'dress',   'red',    'XS,S,M,L',     'casual',   120, 750,  'outfits/dress_3.jpg',   'Bold red bodycon dress with plunging V-neck, great for date nights', 18),
            # SUIT (3)
            ('Navy Blue Formal Suit',       'suit',    'navy',   'S,M,L,XL,XXL', 'formal',   200, 1100, 'outfits/suit_1.jpg',    'Sharp navy formal two-piece suit with slim lapels for corporate occasions', 18),
            ('Charcoal Grey Power Suit',    'suit',    'grey',   'S,M,L,XL',     'formal',   210, 1150, 'outfits/suit_2.jpg',    'Charcoal grey power suit with subtle pinstripes, commands the room', 14),
            ('Pink Anarkali Suit',          'suit',    'pink',   'S,M,L,XL',     'festival', 120, 750,  'outfits/suit_3.jpg',    'Beautiful embroidered pink anarkali suit for festive and religious occasions', 20),
            # KURTA (3)
            ('Mint Green Kurta Set',        'kurta',   'green',  'XS,S,M,L,XL,XXL','casual', 80,  500,  'outfits/kurta_1.jpg',   'Comfortable mint green cotton kurta set with palazzo pants for casual wear', 25),
            ('White Embroidered Kurta',     'kurta',   'white',  'S,M,L,XL',     'festival', 90,  550,  'outfits/kurta_2.jpg',   'Crisp white kurta with intricate chikankari embroidery, perfect for festivals', 22),
            ('Indigo Block-Print Kurta',    'kurta',   'blue',   'S,M,L,XL,XXL', 'casual',   85,  520,  'outfits/kurta_3.jpg',   'Hand block-printed indigo kurta with matching dupatta, boho-ethnic style', 30),
            # ETHNIC (3)
            ('Orange Ethnic Ensemble',      'ethnic',  'orange', 'S,M,L,XL',     'festival', 100, 650,  'outfits/ethnic_1.jpg',  'Vibrant orange ethnic wear with mirror work, ideal for Navratri and Diwali', 22),
            ('Maroon Silk Ethnic Set',      'ethnic',  'maroon', 'XS,S,M,L,XL',  'festival', 130, 780,  'outfits/ethnic_2.jpg',  'Rich maroon silk ethnic co-ord set with gold accents, a festive showstopper', 15),
            ('Multi-Colour Chaniya Choli',  'ethnic',  'multi',  'S,M,L,XL',     'festival', 140, 820,  'outfits/ethnic_3.jpg',  'Colourful traditional chaniya choli with heavy mirror and bandhani work', 18),
        ]

        for o in outfits_data:
            c.execute("INSERT INTO outfits (name, category, color, size, occasion, price_per_hour, price_per_day, image_path, description, stock) VALUES (?,?,?,?,?,?,?,?,?,?)", o)

    conn.commit()
    conn.close()

def login_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if 'user_id' not in session:
            flash('Please login to continue', 'warning')
            return redirect(url_for('login'))
        return f(*args, **kwargs)
    return decorated

def role_required(*roles):
    def decorator(f):
        @wraps(f)
        def decorated(*args, **kwargs):
            if 'user_id' not in session:
                flash('Please login to continue', 'warning')
                return redirect(url_for('login'))
            if session.get('role') not in roles:
                flash('Access denied', 'danger')
                return redirect(url_for('index'))
            return f(*args, **kwargs)
        return decorated
    return decorator


@app.route('/')
def index():
    conn = get_db()
    featured = conn.execute("SELECT * FROM outfits WHERE is_active=1 ORDER BY RANDOM() LIMIT 6").fetchall()
    conn.close()
    return render_template('index.html', featured=featured)


@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        name = request.form.get('name', '').strip()
        email = request.form.get('email', '').strip()
        password = request.form.get('password', '')
        phone = request.form.get('phone', '').strip()
        height = request.form.get('height', 0)
        weight = request.form.get('weight', 0)
        body_shape = request.form.get('body_shape', '')
        size = request.form.get('size', '')
        skin_tone = request.form.get('skin_tone', '')

        if not all([name, email, password]):
            flash('Name, email and password are required', 'danger')
            return render_template('register.html')

        conn = get_db()
        existing = conn.execute("SELECT id FROM users WHERE email=?", (email,)).fetchone()
        if existing:
            flash('Email already registered', 'danger')
            conn.close()
            return render_template('register.html')

        conn.execute(
            "INSERT INTO users (name,email,password,phone,height,weight,body_shape,size,skin_tone) VALUES (?,?,?,?,?,?,?,?,?)",
            (name, email, hash_password(password), phone, height, weight, body_shape, size, skin_tone)
        )
        conn.commit()
        conn.close()
        flash('Registration successful! Please login.', 'success')
        return redirect(url_for('login'))
    return render_template('register.html')


@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        email = request.form.get('email', '').strip()
        password = request.form.get('password', '')

        if not email or not password:
            flash('Email and password are required', 'danger')
            return render_template('login.html')

        conn = get_db()
        user = conn.execute("SELECT * FROM users WHERE email=? AND password=?",
                            (email, hash_password(password))).fetchone()
        conn.close()

        if user:
            session['user_id'] = user['id']
            session['name'] = user['name']
            session['email'] = user['email']
            session['role'] = user['role']
            flash(f'Welcome back, {user["name"]}!', 'success')

            role = user['role']
            if role == 'admin':
                return redirect(url_for('admin_dashboard'))
            elif role == 'staff':
                return redirect(url_for('staff_dashboard'))
            elif role == 'agent':
                return redirect(url_for('agent_dashboard'))
            else:
                return redirect(url_for('browse'))
        else:
            flash('Invalid email or password', 'danger')
    return render_template('login.html')


@app.route('/logout')
def logout():
    session.clear()
    flash('You have been logged out', 'info')
    return redirect(url_for('index'))


@app.route('/profile', methods=['GET', 'POST'])
@login_required
def profile():
    conn = get_db()
    if request.method == 'POST':
        phone = request.form.get('phone', '')
        height = request.form.get('height', 0)
        weight = request.form.get('weight', 0)
        body_shape = request.form.get('body_shape', '')
        size = request.form.get('size', '')
        skin_tone = request.form.get('skin_tone', '')

        conn.execute(
            "UPDATE users SET phone=?,height=?,weight=?,body_shape=?,size=?,skin_tone=? WHERE id=?",
            (phone, height, weight, body_shape, size, skin_tone, session['user_id'])
        )
        conn.commit()
        flash('Profile updated successfully!', 'success')

    user = conn.execute("SELECT * FROM users WHERE id=?", (session['user_id'],)).fetchone()
    orders = conn.execute(
        "SELECT o.*, out.name as outfit_name, out.image_path FROM orders o JOIN outfits out ON o.outfit_id=out.id WHERE o.user_id=? ORDER BY o.created_at DESC",
        (session['user_id'],)
    ).fetchall()
    conn.close()
    return render_template('user/profile.html', user=user, orders=orders)


@app.route('/browse')
@login_required
def browse():
    conn = get_db()
    size_filter = request.args.get('size', '')
    category_filter = request.args.get('category', '')
    color_filter = request.args.get('color', '')
    occasion_filter = request.args.get('occasion', '')
    min_price = request.args.get('min_price', 0)
    max_price = request.args.get('max_price', 9999)

    query = "SELECT * FROM outfits WHERE is_active=1"
    params = []

    if size_filter:
        query += " AND size LIKE ?"
        params.append(f'%{size_filter}%')
    if category_filter:
        query += " AND category=?"
        params.append(category_filter)
    if color_filter:
        query += " AND color LIKE ?"
        params.append(f'%{color_filter}%')
    if occasion_filter:
        query += " AND occasion=?"
        params.append(occasion_filter)

    query += " AND price_per_day BETWEEN ? AND ?"
    params.extend([min_price, max_price])

    outfits = conn.execute(query, params).fetchall()
    categories = conn.execute("SELECT DISTINCT category FROM outfits WHERE is_active=1").fetchall()
    colors = conn.execute("SELECT DISTINCT color FROM outfits WHERE is_active=1").fetchall()
    occasions = conn.execute("SELECT DISTINCT occasion FROM outfits WHERE is_active=1").fetchall()
    conn.close()

    return render_template('user/browse.html', outfits=outfits, categories=categories,
                           colors=colors, occasions=occasions,
                           filters={'size': size_filter, 'category': category_filter,
                                    'color': color_filter, 'occasion': occasion_filter})


@app.route('/outfit/<int:outfit_id>')
@login_required
def outfit_detail(outfit_id):
    conn = get_db()
    outfit = conn.execute("SELECT * FROM outfits WHERE id=?", (outfit_id,)).fetchone()
    if not outfit:
        flash('Outfit not found', 'danger')
        return redirect(url_for('browse'))
    conn.close()
    return render_template('user/outfit_detail.html', outfit=outfit)


@app.route('/recommend')
@login_required
def recommend():
    conn = get_db()
    user = conn.execute("SELECT * FROM users WHERE id=?", (session['user_id'],)).fetchone()
    all_outfits = conn.execute("SELECT * FROM outfits WHERE is_active=1").fetchall()
    conn.close()

    if not user or not user['body_shape']:
        flash('Please complete your profile for personalized recommendations', 'warning')
        return redirect(url_for('profile'))

    recommendations = get_recommendations(user, all_outfits)
    return render_template('user/recommend.html', recommendations=recommendations, user=user)


def get_recommendations(user, outfits):
    body_shape = user['body_shape'] or 'hourglass'
    size = user['size'] or 'M'
    skin_tone = user['skin_tone'] or 'medium'

    body_shape_map = {
        'hourglass': {'best_categories': ['gown', 'dress', 'saree'], 'best_occasions': ['wedding', 'party']},
        'pear': {'best_categories': ['anarkali', 'kurta', 'saree'], 'best_occasions': ['festival', 'casual']},
        'apple': {'best_categories': ['kurta', 'ethnic', 'suit'], 'best_occasions': ['casual', 'formal']},
        'rectangle': {'best_categories': ['lehenga', 'gown', 'dress'], 'best_occasions': ['party', 'wedding']},
        'inverted_triangle': {'best_categories': ['saree', 'lehenga', 'dress'], 'best_occasions': ['wedding', 'festival']},
    }

    skin_tone_color_map = {
        'fair': ['red', 'pink', 'purple', 'navy', 'gold'],
        'medium': ['orange', 'green', 'blue', 'cream', 'gold'],
        'dark': ['white', 'cream', 'gold', 'red', 'orange'],
        'wheatish': ['blue', 'green', 'purple', 'pink', 'coral'],
    }

    prefs = body_shape_map.get(body_shape, body_shape_map['hourglass'])
    best_categories = prefs['best_categories']
    best_occasions = prefs['best_occasions']
    best_colors = skin_tone_color_map.get(skin_tone, ['red', 'blue', 'green'])

    scored = []
    for outfit in outfits:
        score = 0
        sizes = [s.strip() for s in outfit['size'].split(',')]
        if size in sizes:
            score += 40

        if outfit['category'] in best_categories:
            score += 30

        if outfit['color'] in best_colors:
            score += 20

        if outfit['occasion'] in best_occasions:
            score += 10

        scored.append((score, dict(outfit)))

    scored.sort(key=lambda x: x[0], reverse=True)
    return [item[1] for item in scored[:8]]


@app.route('/tryon')
@login_required
def tryon_collection():
    conn = get_db()
    size_filter = request.args.get('size', '')
    category_filter = request.args.get('category', '')
    occasion_filter = request.args.get('occasion', '')

    query = "SELECT * FROM outfits WHERE is_active=1"
    params = []
    if size_filter:
        query += " AND size LIKE ?"
        params.append(f'%{size_filter}%')
    if category_filter:
        query += " AND category=?"
        params.append(category_filter)
    if occasion_filter:
        query += " AND occasion=?"
        params.append(occasion_filter)

    outfits = conn.execute(query, params).fetchall()
    categories = conn.execute("SELECT DISTINCT category FROM outfits WHERE is_active=1").fetchall()
    occasions = conn.execute("SELECT DISTINCT occasion FROM outfits WHERE is_active=1").fetchall()
    conn.close()
    return render_template('user/tryon_collection.html', outfits=outfits,
                           categories=categories, occasions=occasions,
                           filters={'size': size_filter, 'category': category_filter, 'occasion': occasion_filter})


@app.route('/tryon/<int:outfit_id>', methods=['GET', 'POST'])
@login_required
def tryon(outfit_id):
    conn = get_db()
    outfit = conn.execute("SELECT * FROM outfits WHERE id=?", (outfit_id,)).fetchone()
    if not outfit:
        flash('Outfit not found', 'danger')
        return redirect(url_for('tryon_collection'))

    # Fetch 4 other outfits for "switch outfit" suggestions
    other_outfits = conn.execute(
        "SELECT * FROM outfits WHERE is_active=1 AND id != ? ORDER BY RANDOM() LIMIT 4",
        (outfit_id,)
    ).fetchall()

    if request.method == 'POST':
        if 'user_image' not in request.files:
            flash('Please upload your photo', 'danger')
            conn.close()
            return render_template('user/tryon.html', outfit=outfit, other_outfits=other_outfits)

        file = request.files['user_image']
        if file.filename == '':
            flash('No file selected', 'danger')
            conn.close()
            return render_template('user/tryon.html', outfit=outfit, other_outfits=other_outfits)

        if file and allowed_file(file.filename):
            filename = secure_filename(f"user_{session['user_id']}_{int(datetime.now().timestamp())}.jpg")
            upload_path = os.path.join(BASE_DIR, 'static', 'uploads', filename)
            os.makedirs(os.path.dirname(upload_path), exist_ok=True)
            file.save(upload_path)

            result_image = perform_virtual_tryon(upload_path, outfit['image_path'], outfit['name'])

            conn.execute(
                "INSERT INTO tryon_results (user_id, outfit_id, user_image, result_image) VALUES (?,?,?,?)",
                (session['user_id'], outfit_id, f'static/uploads/{filename}', result_image)
            )
            conn.commit()
            conn.close()
            return render_template('user/tryon_result.html', outfit=outfit,
                                   user_image=f'static/uploads/{filename}',
                                   result_image=result_image)
        else:
            flash('Invalid file type. Please upload JPG, PNG, or WEBP', 'danger')

    conn.close()
    return render_template('user/tryon.html', outfit=outfit, other_outfits=other_outfits)


def perform_virtual_tryon(user_image_path, outfit_image_path, outfit_name):
    try:
        outfit_full_path = os.path.join(BASE_DIR, 'static', outfit_image_path)
        if not os.path.exists(outfit_full_path):
            outfit_full_path = os.path.join(BASE_DIR, 'static', 'outfits', 'default.jpg')

        ai_studio_url = "https://aistudio.google.com/apps/drive/1U_ptzZW_61LOMQ5XyQ6d6eV9ghAQBW7D"

        result_filename = f"tryon_result_{int(datetime.now().timestamp())}.jpg"
        result_path = os.path.join(BASE_DIR, 'static', 'uploads', result_filename)

        if os.path.exists(user_image_path):
            import shutil
            shutil.copy(user_image_path, result_path)

        return f'static/uploads/{result_filename}'

    except Exception as e:
        return user_image_path


@app.route('/tryon/ai-studio', methods=['POST'])
@login_required
def tryon_ai_studio():
    data = request.get_json()
    outfit_id = data.get('outfit_id')
    user_image_b64 = data.get('user_image')

    conn = get_db()
    outfit = conn.execute("SELECT * FROM outfits WHERE id=?", (outfit_id,)).fetchone()
    conn.close()

    if not outfit:
        return jsonify({'error': 'Outfit not found'}), 404

    return jsonify({
        'success': True,
        'ai_studio_url': 'https://aistudio.google.com/apps/drive/1U_ptzZW_61LOMQ5XyQ6d6eV9ghAQBW7D?showAssistant=true&showPreview=true',
        'outfit_name': outfit['name'],
        'message': 'Open AI Studio for virtual try-on. Upload your photo and the outfit image there.'
    })


@app.route('/rent/<int:outfit_id>', methods=['GET', 'POST'])
@login_required
def rent(outfit_id):
    conn = get_db()
    outfit = conn.execute("SELECT * FROM outfits WHERE id=?", (outfit_id,)).fetchone()
    if not outfit:
        flash('Outfit not found', 'danger')
        return redirect(url_for('browse'))

    if request.method == 'POST':
        rental_type = request.form.get('rental_type')
        duration = int(request.form.get('duration', 1))
        size = request.form.get('size')
        payment_method = request.form.get('payment_method')
        address = request.form.get('delivery_address', '')
        lat = request.form.get('delivery_lat', 0)
        lng = request.form.get('delivery_lng', 0)
        upi_id = request.form.get('upi_id', '')

        if not all([rental_type, size, payment_method, address]):
            flash('Please fill all required fields', 'danger')
            conn.close()
            return render_template('user/rent.html', outfit=outfit)

        if rental_type == 'hourly':
            total = outfit['price_per_hour'] * duration
        else:
            total = outfit['price_per_day'] * duration

        order_id = conn.execute(
            "INSERT INTO orders (user_id, outfit_id, rental_type, duration, total_price, payment_method, delivery_address, delivery_lat, delivery_lng, status) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (session['user_id'], outfit_id, rental_type, duration, total, payment_method, address, lat, lng, 'pending')
        ).lastrowid

        txn_id = f"TXN{secrets.token_hex(8).upper()}"
        payment_status = 'completed' if payment_method == 'cod' else 'pending'
        conn.execute(
            "INSERT INTO payments (order_id, user_id, amount, method, upi_id, status, transaction_id) VALUES (?,?,?,?,?,?,?)",
            (order_id, session['user_id'], total, payment_method, upi_id, payment_status, txn_id)
        )
        conn.commit()
        conn.close()

        flash(f'Order placed successfully! Your order #{order_id} is confirmed. Total: ₹{total}', 'success')
        return redirect(url_for('order_confirmation', order_id=order_id))

    conn.close()
    return render_template('user/rent.html', outfit=outfit)


@app.route('/order/<int:order_id>')
@login_required
def order_confirmation(order_id):
    conn = get_db()
    order = conn.execute(
        "SELECT o.*, out.name as outfit_name, out.image_path, u.name as user_name FROM orders o JOIN outfits out ON o.outfit_id=out.id JOIN users u ON o.user_id=u.id WHERE o.id=? AND o.user_id=?",
        (order_id, session['user_id'])
    ).fetchone()
    payment = conn.execute("SELECT * FROM payments WHERE order_id=?", (order_id,)).fetchone()
    conn.close()

    if not order:
        flash('Order not found', 'danger')
        return redirect(url_for('browse'))

    return render_template('user/order_confirmation.html', order=order, payment=payment)


@app.route('/track/<int:order_id>')
@login_required
def track_order(order_id):
    conn = get_db()
    order = conn.execute(
        "SELECT o.*, out.name as outfit_name, u.name as user_name, da.current_lat, da.current_lng FROM orders o JOIN outfits out ON o.outfit_id=out.id JOIN users u ON o.user_id=u.id LEFT JOIN delivery_agents da ON o.agent_id=da.id WHERE o.id=? AND o.user_id=?",
        (order_id, session['user_id'])
    ).fetchone()
    conn.close()

    if not order:
        flash('Order not found', 'danger')
        return redirect(url_for('profile'))

    return render_template('user/track_order.html', order=order)


@app.route('/api/agent-location/<int:order_id>')
@login_required
def get_agent_location(order_id):
    conn = get_db()
    data = conn.execute(
        "SELECT da.current_lat, da.current_lng FROM orders o JOIN delivery_agents da ON o.agent_id=da.id WHERE o.id=?",
        (order_id,)
    ).fetchone()
    conn.close()
    if data:
        return jsonify({'lat': data['current_lat'], 'lng': data['current_lng']})
    return jsonify({'lat': 19.0760, 'lng': 72.8777})


@app.route('/staff')
@role_required('staff', 'admin')
def staff_dashboard():
    conn = get_db()
    outfits = conn.execute("SELECT * FROM outfits ORDER BY created_at DESC").fetchall()
    orders = conn.execute(
        "SELECT o.*, u.name as user_name, out.name as outfit_name FROM orders o JOIN users u ON o.user_id=u.id JOIN outfits out ON o.outfit_id=out.id ORDER BY o.created_at DESC LIMIT 20"
    ).fetchall()
    agents = conn.execute(
        "SELECT da.*, u.name FROM delivery_agents da JOIN users u ON da.user_id=u.id"
    ).fetchall()
    stats = {
        'total_outfits': conn.execute("SELECT COUNT(*) FROM outfits").fetchone()[0],
        'pending_orders': conn.execute("SELECT COUNT(*) FROM orders WHERE status='pending'").fetchone()[0],
        'active_orders': conn.execute("SELECT COUNT(*) FROM orders WHERE status='active'").fetchone()[0],
    }
    conn.close()
    return render_template('staff/dashboard.html', outfits=outfits, orders=orders, agents=agents, stats=stats)


@app.route('/staff/outfit/add', methods=['GET', 'POST'])
@role_required('staff', 'admin')
def add_outfit():
    if request.method == 'POST':
        name = request.form.get('name')
        category = request.form.get('category')
        color = request.form.get('color')
        size = ','.join(request.form.getlist('size'))
        occasion = request.form.get('occasion')
        price_per_hour = request.form.get('price_per_hour', 100)
        price_per_day = request.form.get('price_per_day', 700)
        description = request.form.get('description', '')
        stock = request.form.get('stock', 10)

        image_path = 'outfits/default.jpg'
        if 'image' in request.files:
            file = request.files['image']
            if file and allowed_file(file.filename):
                filename = secure_filename(f"outfit_{secrets.token_hex(8)}.jpg")
                save_path = os.path.join(BASE_DIR, 'static', 'outfits', filename)
                os.makedirs(os.path.dirname(save_path), exist_ok=True)
                file.save(save_path)
                image_path = f'outfits/{filename}'

        conn = get_db()
        conn.execute(
            "INSERT INTO outfits (name,category,color,size,occasion,price_per_hour,price_per_day,image_path,description,stock) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (name, category, color, size, occasion, price_per_hour, price_per_day, image_path, description, stock)
        )
        conn.commit()
        conn.close()
        flash('Outfit added successfully!', 'success')
        return redirect(url_for('staff_dashboard'))

    return render_template('staff/add_outfit.html')


@app.route('/staff/outfit/edit/<int:outfit_id>', methods=['GET', 'POST'])
@role_required('staff', 'admin')
def edit_outfit(outfit_id):
    conn = get_db()
    outfit = conn.execute("SELECT * FROM outfits WHERE id=?", (outfit_id,)).fetchone()
    if not outfit:
        flash('Outfit not found', 'danger')
        conn.close()
        return redirect(url_for('staff_dashboard'))

    if request.method == 'POST':
        name = request.form.get('name')
        category = request.form.get('category')
        color = request.form.get('color')
        size = ','.join(request.form.getlist('size'))
        occasion = request.form.get('occasion')
        price_per_hour = request.form.get('price_per_hour')
        price_per_day = request.form.get('price_per_day')
        description = request.form.get('description')
        stock = request.form.get('stock')
        is_active = 1 if request.form.get('is_active') else 0

        conn.execute(
            "UPDATE outfits SET name=?,category=?,color=?,size=?,occasion=?,price_per_hour=?,price_per_day=?,description=?,stock=?,is_active=? WHERE id=?",
            (name, category, color, size, occasion, price_per_hour, price_per_day, description, stock, is_active, outfit_id)
        )
        conn.commit()
        flash('Outfit updated!', 'success')
        conn.close()
        return redirect(url_for('staff_dashboard'))

    conn.close()
    return render_template('staff/edit_outfit.html', outfit=outfit)


@app.route('/staff/order/approve/<int:order_id>', methods=['POST'])
@role_required('staff', 'admin')
def approve_order(order_id):
    agent_id = request.form.get('agent_id')
    conn = get_db()
    conn.execute("UPDATE orders SET status='active', agent_id=? WHERE id=?", (agent_id, order_id))
    conn.commit()
    conn.close()
    flash('Order approved and agent assigned!', 'success')
    return redirect(url_for('staff_dashboard'))


@app.route('/agent')
@role_required('agent', 'admin')
def agent_dashboard():
    conn = get_db()
    user_id = session['user_id']
    agent = conn.execute("SELECT * FROM delivery_agents WHERE user_id=?", (user_id,)).fetchone()

    if not agent:
        flash('Agent profile not found', 'danger')
        conn.close()
        return redirect(url_for('index'))

    orders = conn.execute(
        "SELECT o.*, u.name as customer_name, u.phone as customer_phone, out.name as outfit_name FROM orders o JOIN users u ON o.user_id=u.id JOIN outfits out ON o.outfit_id=out.id WHERE o.agent_id=? ORDER BY o.created_at DESC",
        (agent['id'],)
    ).fetchall()
    conn.close()
    return render_template('delivery/dashboard.html', agent=agent, orders=orders)


@app.route('/agent/update-location', methods=['POST'])
@role_required('agent', 'admin')
def update_agent_location():
    data = request.get_json()
    lat = data.get('lat')
    lng = data.get('lng')
    conn = get_db()
    conn.execute("UPDATE delivery_agents SET current_lat=?, current_lng=? WHERE user_id=?",
                 (lat, lng, session['user_id']))
    conn.commit()
    conn.close()
    return jsonify({'success': True})


@app.route('/agent/update-status/<int:order_id>', methods=['POST'])
@role_required('agent', 'admin')
def update_order_status(order_id):
    status = request.form.get('status')
    conn = get_db()
    conn.execute("UPDATE orders SET status=? WHERE id=?", (status, order_id))
    if status == 'delivered':
        conn.execute("UPDATE delivery_agents SET total_deliveries=total_deliveries+1 WHERE user_id=?",
                     (session['user_id'],))
    conn.commit()
    conn.close()
    flash(f'Order status updated to {status}!', 'success')
    return redirect(url_for('agent_dashboard'))


@app.route('/admin')
@role_required('admin')
def admin_dashboard():
    conn = get_db()
    stats = {
        'total_users': conn.execute("SELECT COUNT(*) FROM users WHERE role='user'").fetchone()[0],
        'total_outfits': conn.execute("SELECT COUNT(*) FROM outfits").fetchone()[0],
        'total_orders': conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0],
        'total_revenue': conn.execute("SELECT COALESCE(SUM(amount),0) FROM payments WHERE status='completed'").fetchone()[0],
        'pending_orders': conn.execute("SELECT COUNT(*) FROM orders WHERE status='pending'").fetchone()[0],
        'active_orders': conn.execute("SELECT COUNT(*) FROM orders WHERE status='active'").fetchone()[0],
        'delivered_orders': conn.execute("SELECT COUNT(*) FROM orders WHERE status='delivered'").fetchone()[0],
    }
    users = conn.execute("SELECT * FROM users ORDER BY created_at DESC LIMIT 10").fetchall()
    orders = conn.execute(
        "SELECT o.*, u.name as user_name, out.name as outfit_name FROM orders o JOIN users u ON o.user_id=u.id JOIN outfits out ON o.outfit_id=out.id ORDER BY o.created_at DESC LIMIT 20"
    ).fetchall()
    revenue_data = conn.execute(
        "SELECT DATE(created_at) as date, SUM(amount) as total FROM payments WHERE status='completed' GROUP BY DATE(created_at) ORDER BY date DESC LIMIT 7"
    ).fetchall()
    conn.close()
    return render_template('admin/dashboard.html', stats=stats, users=users, orders=orders, revenue_data=revenue_data)


@app.route('/admin/users')
@role_required('admin')
def admin_users():
    conn = get_db()
    users = conn.execute("SELECT * FROM users ORDER BY created_at DESC").fetchall()
    conn.close()
    return render_template('admin/users.html', users=users)


@app.route('/admin/user/role/<int:user_id>', methods=['POST'])
@role_required('admin')
def change_user_role(user_id):
    role = request.form.get('role')
    conn = get_db()
    conn.execute("UPDATE users SET role=? WHERE id=?", (role, user_id))
    conn.commit()
    conn.close()
    flash('User role updated!', 'success')
    return redirect(url_for('admin_users'))


@app.route('/admin/orders')
@role_required('admin')
def admin_orders():
    conn = get_db()
    orders = conn.execute(
        "SELECT o.*, u.name as user_name, out.name as outfit_name FROM orders o JOIN users u ON o.user_id=u.id JOIN outfits out ON o.outfit_id=out.id ORDER BY o.created_at DESC"
    ).fetchall()
    conn.close()
    return render_template('admin/orders.html', orders=orders)


@app.route('/admin/analytics')
@role_required('admin')
def admin_analytics():
    conn = get_db()
    category_stats = conn.execute(
        "SELECT out.category, COUNT(*) as count, SUM(o.total_price) as revenue FROM orders o JOIN outfits out ON o.outfit_id=out.id GROUP BY out.category"
    ).fetchall()
    payment_stats = conn.execute(
        "SELECT payment_method, COUNT(*) as count FROM orders GROUP BY payment_method"
    ).fetchall()
    conn.close()
    return render_template('admin/analytics.html', category_stats=category_stats, payment_stats=payment_stats)


@app.route('/static/outfits/<filename>')
def serve_outfit(filename):
    return send_from_directory(os.path.join(BASE_DIR, 'static', 'outfits'), filename)


if __name__ == '__main__':
    init_db()
    app.run(debug=True, host='0.0.0.0', port=5000)
