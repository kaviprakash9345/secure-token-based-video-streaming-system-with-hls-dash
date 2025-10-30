import os
import subprocess
import logging
import tempfile
import shutil
from pathlib import Path
from datetime import datetime
from urllib.parse import quote

# Configure logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(name)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

class VideoProcessor:
    def __init__(self, videos_dir="videos", hls_output_dir="hls_output"):
        self.videos_dir = Path(videos_dir)
        self.hls_output_dir = Path(hls_output_dir)
        # Allow overriding ffmpeg binary path via env (e.g., C:\\ffmpeg\\bin\\ffmpeg.exe)
        self.ffmpeg_bin = os.getenv('FFMPEG_BIN', 'ffmpeg')
        
        # Create directories if they don't exist
        self.videos_dir.mkdir(exist_ok=True)
        self.hls_output_dir.mkdir(exist_ok=True)
    
    def get_video_path(self, video_id):
        """Get the path to a video file by ID"""
        # Look for common video extensions
        extensions = ['.mp4', '.avi', '.mov', '.mkv', '.webm', '.flv']
        
        for ext in extensions:
            video_path = self.videos_dir / f"{video_id}{ext}"
            if video_path.exists():
                return video_path
        
        return None
    
    def get_hls_output_dir(self, video_id):
        """Get the HLS output directory for a video"""
        output_dir = self.hls_output_dir / video_id
        output_dir.mkdir(exist_ok=True)
        return output_dir
    
    def _add_watermark(self, input_path, output_path, user_id):
        """
        Add a watermark with user ID and timestamp to the video.
        
        Args:
            input_path (Path): Path to input video
            output_path (Path): Path to save watermarked video
            user_id (str): User ID to include in watermark
            
        Returns:
            bool: True if successful, False otherwise
        """
        timestamp = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        watermark_text = f"{user_id} • {timestamp}"
        
        # Escape special characters in the watermark text
        escaped_text = watermark_text.replace('\\', '\\\\').replace(':', '\\:')
        
        # FFmpeg filter to add watermark text
        filter_complex = (
            f"drawtext=text='{escaped_text}':fontcolor=white:fontsize=24:"
            f"box=1:boxcolor=black@0.5:boxborderw=5:"
            f"x=(w-text_w-20):y=(h-text_h-20):"
            f"fontfile=arial.ttf"
        )
        
        cmd = [
            self.ffmpeg_bin,
            '-i', str(input_path),
            '-vf', filter_complex,
            '-c:a', 'copy',  # Copy audio without re-encoding
            '-y',  # Overwrite output file if it exists
            str(output_path)
        ]
        
        try:
            logger.info(f"Adding watermark with text: {watermark_text}")
            result = subprocess.run(cmd, capture_output=True, text=True)
            
            if result.returncode != 0:
                logger.error(f"FFmpeg watermark error: {result.stderr}")
                return False
                
            return True
            
        except Exception as e:
            logger.error(f"Error adding watermark: {e}")
            return False
    
    def convert_to_hls(self, video_id, user_id=None, segment_duration=10):
        """
        Convert a video to HLS format using ffmpeg with optional watermarking.
        
        Args:
            video_id (str): The ID of the video to convert (without extension)
            user_id (str, optional): User ID for watermarking
            segment_duration (int): Duration of each segment in seconds (default: 10)
            
        Returns:
            bool: True if conversion was successful, False otherwise
        """
        video_path = self.get_video_path(video_id)
        output_dir = self.hls_output_dir / video_id
        output_dir.mkdir(exist_ok=True)
        
        playlist_path = output_dir / 'playlist.m3u8'
        
        # Check if HLS files already exist and are not expired
        if playlist_path.exists():
            # Check if we need to regenerate with a new watermark
            if user_id is None:
                logger.info(f"Using existing HLS files for video: {video_id}")
                return True
            
            # For now, we'll just use existing files if they exist
            # In production, you might want to implement a cache invalidation strategy
            logger.info(f"Using existing HLS files for video: {video_id} (watermark not updated)")
            return True
            
        if not video_path.exists():
            logger.error(f"Video file not found: {video_path}")
            return False
            
        try:
            # Create a temporary file for watermarked video if needed
            temp_video = None
            if user_id:
                with tempfile.NamedTemporaryFile(suffix='.mp4', delete=False) as temp:
                    temp_video = Path(temp.name)
                
                if not self._add_watermark(video_path, temp_video, user_id):
                    logger.warning("Failed to add watermark, using original video")
                    temp_video = None
            
            # Use watermarked video if available, otherwise use original
            input_path = str(temp_video) if temp_video else str(video_path)
            
            # FFmpeg command to convert video to HLS
            cmd = [
                self.ffmpeg_bin,
                '-i', input_path,
                '-c:v', 'libx264',           # Video codec
                '-c:a', 'aac',               # Audio codec
                '-hls_time', str(segment_duration),  # Segment duration
                '-hls_playlist_type', 'vod', # Video on demand
                '-hls_segment_filename', str(output_dir / 'segment_%03d.ts'),
                '-start_number', '0',
                '-hls_flags', 'independent_segments',
                '-hls_list_size', '0',
                str(playlist_path)
            ]
            
            logger.info(f"Running command: {' '.join(cmd)}")
            
            # Run FFmpeg command
            result = subprocess.run(cmd, capture_output=True, text=True)
            
            # Clean up temporary file if it was created
            if temp_video and temp_video.exists():
                temp_video.unlink()
            
            if result.returncode != 0:
                logger.error(f"FFmpeg error: {result.stderr}")
                return False
                
            logger.info(f"Successfully converted video to HLS: {video_id}")
            return True
            
        except FileNotFoundError:
            logger.error("FFmpeg not found. Set FFMPEG_BIN in .env to your ffmpeg executable or add it to PATH")
            return False
        except Exception as e:
            logger.error(f"Error converting video to HLS: {e}")
            # Clean up temporary file if it exists and there was an error
            if 'temp_video' in locals() and temp_video and temp_video.exists():
                temp_video.unlink()
            return False
    
    def get_playlist_path(self, video_id):
        """Get the path to the HLS playlist file"""
        output_dir = self.get_hls_output_dir(video_id)
        return output_dir / "playlist.m3u8"
    
    def get_segment_path(self, video_id, segment_name):
        """Get the path to a specific HLS segment"""
        output_dir = self.get_hls_output_dir(video_id)
        return output_dir / segment_name
    
    def list_available_videos(self):
        """List all available video files"""
        videos = []
        extensions = ['.mp4', '.avi', '.mov', '.mkv', '.webm', '.flv']
        
        for video_file in self.videos_dir.iterdir():
            if video_file.is_file() and video_file.suffix.lower() in extensions:
                video_id = video_file.stem
                videos.append({
                    'id': video_id,
                    'filename': video_file.name,
                    'path': str(video_file),
                    'size': video_file.stat().st_size
                })
        
        return videos
    
    def cleanup_hls_files(self, video_id):
        """Remove HLS files for a video"""
        output_dir = self.get_hls_output_dir(video_id)
        if output_dir.exists():
            for file in output_dir.iterdir():
                file.unlink()
            output_dir.rmdir()
            logger.info(f"Cleaned up HLS files for video: {video_id}")
