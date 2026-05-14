import os
import re
from datetime import datetime
from flask import Flask, render_template, request, redirect, url_for, flash, session, g
from flask_sqlalchemy import SQLAlchemy
from flask_login import LoginManager, UserMixin, login_user, logout_user, login_required, current_user
from werkzeug.security import generate_password_hash, check_password_hash
from dotenv import load_dotenv

load_dotenv()

app = Flask(__name__)
app.config['SECRET_KEY'] = os.getenv('SECRET_KEY', 'dev-secret-key-change-in-production')
app.config['SQLALCHEMY_DATABASE_URI'] = os.getenv('DATABASE_URL', 'sqlite:///moodboard.db')
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

db = SQLAlchemy(app)
login_manager = LoginManager(app)
login_manager.login_view = 'login'

# Blocklist for moderation
BLOCKLIST = {'spam', 'badword', 'offensive', 'hate'}  # Replace with real list

def contains_blocked(text):
    words = set(re.sub(r'[^a-zA-Z0-9 ]', '', text.lower()).split())
    return bool(words.intersection(BLOCKLIST))

# Models
class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    email = db.Column(db.String(120), unique=True, nullable=False)
    password_hash = db.Column(db.String(200), nullable=False)
    posts = db.relationship('Post', backref='author', lazy=True)
    comments = db.relationship('Comment', backref='author', lazy=True)
    reactions = db.relationship('Reaction', backref='user', lazy=True)

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)

class Post(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(200), nullable=False)
    description = db.Column(db.Text, nullable=True)
    image_url = db.Column(db.String(500), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    author_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    comments = db.relationship('Comment', backref='post', lazy=True, cascade='all, delete-orphan')
    reactions = db.relationship('Reaction', backref='post', lazy=True, cascade='all, delete-orphan')

    @property
    def like_count(self):
        return Reaction.query.filter_by(post_id=self.id, type='like').count()

    @property
    def heart_count(self):
        return Reaction.query.filter_by(post_id=self.id, type='heart').count()

    @property
    def reaction_summary(self):
        return {'like': self.like_count, 'heart': self.heart_count}

class Comment(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    content = db.Column(db.Text, nullable=False)
    pin_x = db.Column(db.Float, nullable=True)  # optional pixel-pin coordinates
    pin_y = db.Column(db.Float, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    post_id = db.Column(db.Integer, db.ForeignKey('post.id'), nullable=False)
    author_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)

class Reaction(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    type = db.Column(db.String(20), nullable=False)  # 'like', 'heart'
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    post_id = db.Column(db.Integer, db.ForeignKey('post.id'), nullable=False)
    __table_args__ = (db.UniqueConstraint('user_id', 'post_id', 'type', name='unique_reaction'),)

@login_manager.user_loader
def load_user(user_id):
    return User.query.get(int(user_id))

# Routes
@app.route('/')
def index():
    page = request.args.get('page', 1, type=int)
    posts = Post.query.order_by(Post.created_at.desc()).paginate(page=page, per_page=10, error_out=False)
    return render_template('base.html', page='feed', posts=posts.items, pagination=posts)

@app.route('/post/<int:post_id>')
def post_detail(post_id):
    post = Post.query.get_or_404(post_id)
    return render_template('base.html', page='post', post=post)

@app.route('/create', methods=['GET', 'POST'])
@login_required
def create_post():
    if request.method == 'POST':
        title = request.form.get('title', '').strip()
        description = request.form.get('description', '').strip()
        image_url = request.form.get('image_url', '').strip()
        if not title:
            flash('Title is required.', 'error')
            return render_template('base.html', page='create')
        if contains_blocked(title + ' ' + description):
            flash('Your post contains inappropriate language.', 'error')
            return render_template('base.html', page='create')
        post = Post(title=title, description=description, image_url=image_url, author=current_user)
        db.session.add(post)
        db.session.commit()
        flash('Mood board created!', 'success')
        return redirect(url_for('index'))
    return render_template('base.html', page='create')

@app.route('/post/<int:post_id>/comment', methods=['POST'])
@login_required
def add_comment(post_id):
    post = Post.query.get_or_404(post_id)
    content = request.form.get('content', '').strip()
    pin_x = request.form.get('pin_x', type=float)
    pin_y = request.form.get('pin_y', type=float)
    if not content:
        flash('Comment cannot be empty.', 'error')
        return redirect(url_for('post_detail', post_id=post_id))
    if contains_blocked(content):
        flash('Your comment contains inappropriate language.', 'error')
        return redirect(url_for('post_detail', post_id=post_id))
    comment = Comment(content=content, pin_x=pin_x, pin_y=pin_y, post=post, author=current_user)
    db.session.add(comment)
    db.session.commit()
    flash('Comment added!', 'success')
    return redirect(url_for('post_detail', post_id=post_id))

@app.route('/react/<int:post_id>/<string:reaction_type>')
@login_required
def toggle_reaction(post_id, reaction_type):
    if reaction_type not in ['like', 'heart']:
        flash('Invalid reaction.', 'error')
        return redirect(request.referrer or url_for('index'))
    existing = Reaction.query.filter_by(user_id=current_user.id, post_id=post_id, type=reaction_type).first()
    if existing:
        db.session.delete(existing)
        db.session.commit()
        flash('Reaction removed.', 'info')
    else:
        reaction = Reaction(type=reaction_type, user_id=current_user.id, post_id=post_id)
        db.session.add(reaction)
        db.session.commit()
        flash('Reaction added!', 'success')
    return redirect(request.referrer or url_for('index'))

@app.route('/login', methods=['GET', 'POST'])
def login():
    if current_user.is_authenticated:
        return redirect(url_for('index'))
    if request.method == 'POST':
        username = request.form.get('username')
        password = request.form.get('password')
        user = User.query.filter_by(username=username).first()
        if user and user.check_password(password):
            login_user(user)
            flash('Logged in successfully.', 'success')
            return redirect(url_for('index'))
        flash('Invalid username or password.', 'error')
    return render_template('base.html', page='auth', auth_mode='login')

@app.route('/register', methods=['GET', 'POST'])
def register():
    if current_user.is_authenticated:
        return redirect(url_for('index'))
    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        email = request.form.get('email', '').strip()
        password = request.form.get('password')
        confirm = request.form.get('confirm')
        if not username or not email or not password:
            flash('All fields required.', 'error')
            return render_template('base.html', page='auth', auth_mode='register')
        if password != confirm:
            flash('Passwords do not match.', 'error')
            return render_template('base.html', page='auth', auth_mode='register')
        if contains_blocked(username):
            flash('Username contains inappropriate language.', 'error')
            return render_template('base.html', page='auth', auth_mode='register')
        if User.query.filter((User.username == username) | (User.email == email)).first():
            flash('Username or email already exists.', 'error')
            return render_template('base.html', page='auth', auth_mode='register')
        user = User(username=username, email=email)
        user.set_password(password)
        db.session.add(user)
        db.session.commit()
        login_user(user)
        flash('Account created!', 'success')
        return redirect(url_for('index'))
    return render_template('base.html', page='auth', auth_mode='register')

@app.route('/logout')
@login_required
def logout():
    logout_user()
    flash('Logged out.', 'info')
    return redirect(url_for('index'))

if __name__ == '__main__':
    with app.app_context():
        db.create_all()
    app.run(debug=True)
# recheck this
# idk
