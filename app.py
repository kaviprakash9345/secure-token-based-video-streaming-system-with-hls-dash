import os
import jwt
import datetime
import logging
from flask import Flask, request, jsonify, send_file, render_template, abort, redirect, url_for, flash
from flask_sqlalchemy import SQLAlchemy
from flask_login import LoginManager, UserMixin, login_user, login_required, logout_user, current_user
from werkzeug.security import generate_password_hash, check_password_hash
from flask_wtf import FlaskForm
from wtforms import StringField, PasswordField, SubmitField
from wtforms.validators import DataRequired, Email, Length, EqualTo
from flask_cors import CORS
from dotenv import load_dotenv
from pathlib import Path
from video_processor import VideoProcessor

# Load environment variables
load_dotenv()

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

app = Flask(__name__)
CORS(app)

# Configuration
app.config['SECRET_KEY'] = os.getenv('SECRET_KEY', 'default-secret-key')
app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///site.db'
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

# Initialize extensions
db = SQLAlchemy(app)
login_manager = LoginManager(app)
login_manager.login_view = 'login'
login_manager.login_message_category = 'info'

TOKEN_EXPIRY_MINUTES = int(os.getenv('TOKEN_EXPIRY_MINUTES', 5))

# Database Models
class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(20), unique=True, nullable=False)
    email = db.Column(db.String(120), unique=True, nullable=False)
    password_hash = db.Column(db.String(128))
    videos = db.relationship('Video', backref='owner', lazy=True)

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)

class Video(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    filename = db.Column(db.String(255), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)

# Forms
class RegistrationForm(FlaskForm):
    username = StringField('Username', validators=[DataRequired(), Length(min=4, max=20)])
    email = StringField('Email', validators=[DataRequired(), Email()])
    password = PasswordField('Password', validators=[DataRequired()])
    confirm_password = PasswordField('Confirm Password', validators=[DataRequired(), EqualTo('password')])
    submit = SubmitField('Sign Up')

class LoginForm(FlaskForm):
    email = StringField('Email', validators=[DataRequired(), Email()])
    password = PasswordField('Password', validators=[DataRequired()])
    submit = SubmitField('Login')

@login_manager.user_loader
def load_user(user_id):
    return User.query.get(int(user_id))

# Initialize video processor
video_processor = VideoProcessor()

# In-memory store for active tokens (in production, use Redis or database)
active_tokens = set()

def generate_token(video_id, user_id="anonymous"):
    """Generate JWT token for video access"""
    expiry_time = datetime.datetime.utcnow() + datetime.timedelta(minutes=TOKEN_EXPIRY_MINUTES)
    
    payload = {
        'video_id': video_id,
        'user_id': user_id,
        'exp': expiry_time,
        'iat': datetime.datetime.utcnow()
    }
    
    token = jwt.encode(payload, app.config['SECRET_KEY'], algorithm='HS256')
    active_tokens.add(token)
    
    logger.info(f"Generated token for video {video_id}, expires at {expiry_time}")
    return token

def validate_token(token):
    """Validate JWT token and return payload if valid"""
    try:
        # Check if token is in active tokens
        if token not in active_tokens:
            logger.warning("Token not in active tokens list")
            return None
        
        # Decode and validate token
        payload = jwt.decode(token, app.config['SECRET_KEY'], algorithms=['HS256'])
        return payload
    
    except jwt.ExpiredSignatureError:
        logger.warning("Token has expired")
        # Remove expired token from active tokens
        active_tokens.discard(token)
        return None
    except jwt.InvalidTokenError as e:
        logger.warning(f"Invalid token: {e}")
        return None

def expire_token(token):
    """Manually expire a token"""
    active_tokens.discard(token)
    logger.info("Token manually expired")

@app.route('/')
@login_required
def index():
    """Main page with video player"""
    # Get all videos from the videos directory
    videos = []
    for file in os.listdir(video_processor.videos_dir):
        if file.lower().endswith(('.mp4', '.avi', '.mov', '.mkv', '.webm', '.flv')):
            file_path = video_processor.videos_dir / file
            videos.append({
                'id': file_path.stem,
                'filename': file,
                'size': file_path.stat().st_size
            })
    return render_template('index.html', videos=videos)

@app.route('/register', methods=['GET', 'POST'])
def register():
    if current_user.is_authenticated:
        return redirect(url_for('index'))
    form = RegistrationForm()
    if form.validate_on_submit():
        hashed_password = generate_password_hash(form.password.data)
        user = User(username=form.username.data, email=form.email.data, password_hash=hashed_password)
        db.session.add(user)
        db.session.commit()
        flash('Your account has been created! You can now log in.', 'success')
        return redirect(url_for('login'))
    return render_template('register.html', title='Register', form=form)

@app.route('/login', methods=['GET', 'POST'])
def login():
    if current_user.is_authenticated:
        return redirect(url_for('index'))
    form = LoginForm()
    if form.validate_on_submit():
        user = User.query.filter_by(email=form.email.data).first()
        if user and check_password_hash(user.password_hash, form.password.data):
            login_user(user, remember=True)
            next_page = request.args.get('next')
            return redirect(next_page) if next_page else redirect(url_for('index'))
        else:
            flash('Login Unsuccessful. Please check email and password', 'danger')
    return render_template('login.html', title='Login', form=form)

@app.route('/logout')
@login_required
def logout():
    logout_user()
    return redirect(url_for('login'))

@app.route('/generate_token/<video_id>', methods=['POST'])
def generate_video_token(video_id):
    """Generate access token for a video"""
    try:
        # Check if video exists
        video_path = video_processor.get_video_path(video_id)
        if not video_path or not video_path.exists():
            return jsonify({'error': 'Video not found'}), 404
        
        # Get user ID from request or generate a random one
        data = request.get_json() or {}
        user_id = data.get('user_id', f'user_{int(datetime.datetime.utcnow().timestamp())}')
        
        # Generate token
        token = generate_token(video_id, user_id)
        
        # Convert to HLS with user ID for watermarking
        if not video_processor.convert_to_hls(video_id, user_id=user_id):
            logger.error(f'Failed to convert video {video_id} to HLS')
            return jsonify({'error': 'Failed to process video'}), 500
        
        # Get HLS playlist URL
        playlist_url = f'/video/{video_id}/{token}/playlist.m3u8'
        
        return jsonify({
            'token': token,
            'video_id': video_id,
            'expires_in_minutes': TOKEN_EXPIRY_MINUTES,
            'playlist_url': playlist_url,
            'user_id': user_id
        })
        
    except Exception as e:
        logger.error(f'Error generating token: {e}')
        return jsonify({'error': 'Internal server error'}), 500

@app.route('/video/<video_id>/<token>/playlist.m3u8')
def get_playlist(video_id, token):
    """Get HLS playlist file"""
    # Validate token
    payload = validate_token(token)
    if not payload or payload.get('video_id') != video_id:
        abort(403)
    
    # Resolve playlist path for the video
    playlist_path = video_processor.get_playlist_path(video_id)
    if not playlist_path.exists():
        abort(404)
    
    # Modify playlist to include token in segment URLs
    with open(playlist_path, 'r') as f:
        content = f.read()
    
    # Replace segment filenames with tokenized URLs
    lines = content.split('\n')
    modified_lines = []
    
    for line in lines:
        if line.endswith('.ts'):
            # Replace segment filename with full URL including token
            segment_name = line.strip()
            tokenized_url = f'/video/{video_id}/{token}/{segment_name}'
            modified_lines.append(tokenized_url)
        else:
            modified_lines.append(line)
    
    modified_content = '\n'.join(modified_lines)
    
    return modified_content, 200, {
        'Content-Type': 'application/vnd.apple.mpegurl',
        'Cache-Control': 'no-cache'
    }

@app.route('/video/<video_id>/<token>/<segment_name>')
def get_segment(video_id, token, segment_name):
    """Get HLS video segment"""
    # Validate token
    payload = validate_token(token)
    if not payload or payload.get('video_id') != video_id:
        abort(403)
    
    # Validate segment name to prevent path traversal
    if not segment_name.endswith('.ts') or '/' in segment_name or '\\' in segment_name:
        abort(400)
    
    segment_path = video_processor.get_segment_path(video_id, segment_name)
    if not segment_path.exists():
        abort(404)
    
    # Flask 2.3+: send_file no longer accepts cache_timeout; set headers manually
    resp = send_file(
        segment_path,
        mimetype='video/mp2t',
        as_attachment=False
    )
    resp.headers['Cache-Control'] = 'no-store, no-cache, must-revalidate, max-age=0'
    return resp

@app.route('/expire_token', methods=['POST'])
def expire_token_endpoint():
    """Manually expire a token"""
    data = request.get_json()
    if not data or 'token' not in data:
        return jsonify({'error': 'Token required'}), 400
    
    token = data['token']
    expire_token(token)
    
    return jsonify({'message': 'Token expired successfully'})

@app.route('/validate_token', methods=['POST'])
def validate_token_endpoint():
    """Validate if a token is still active"""
    data = request.get_json()
    if not data or 'token' not in data:
        return jsonify({'error': 'Token required'}), 400
    
    token = data['token']
    payload = validate_token(token)
    
    if payload:
        return jsonify({
            'valid': True,
            'video_id': payload.get('video_id'),
            'user_id': payload.get('user_id'),
            'expires_at': payload.get('exp')
        })
    else:
        return jsonify({'valid': False}), 403

@app.route('/videos')
@login_required
def list_videos():
    """List all available videos (for authenticated users)"""
    videos = []
    # Get all video files in the videos directory
    for file in os.listdir(video_processor.videos_dir):
        if file.lower().endswith(('.mp4', '.avi', '.mov', '.mkv', '.webm', '.flv')):
            file_path = video_processor.videos_dir / file
            videos.append({
                'id': file_path.stem,
                'filename': file,
                'size': file_path.stat().st_size
            })
    return videos

@app.errorhandler(403)
def forbidden(error):
    return jsonify({'error': 'Access forbidden - invalid or expired token'}), 403

@app.errorhandler(404)
def not_found(error):
    return jsonify({'error': 'Resource not found'}), 404

if __name__ == '__main__':
    # Ensure required directories exist
    os.makedirs('videos', exist_ok=True)
    os.makedirs('hls_output', exist_ok=True)
    
    # Create database tables
    with app.app_context():
        db.create_all()
    
    # Start the server
    app.run(host='0.0.0.0', port=5000, debug=True)
