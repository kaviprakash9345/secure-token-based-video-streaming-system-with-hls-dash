// Global variables
let currentToken = null;
let currentVideoId = null;
let hls = null;
let sessionActive = false;
let tokenExpiryTimer = null;
let visibilityCheckInterval = null;

// Security and session management
class SecurityManager {
    constructor() {
        this.setupEventListeners();
        this.isFullscreen = false;
        this.sessionExpired = false;
    }

    setupEventListeners() {
        // Disable right-click context menu
        document.addEventListener('contextmenu', (e) => {
            if (sessionActive) {
                e.preventDefault();
                this.expireSession('Right-click detected');
                return false;
            }
        });

        // Disable F12, Ctrl+Shift+I, Ctrl+U, etc.
        document.addEventListener('keydown', (e) => {
            if (sessionActive) {
                // F12 or Ctrl+Shift+I (Developer Tools)
                if (e.key === 'F12' || (e.ctrlKey && e.shiftKey && e.key === 'I')) {
                    e.preventDefault();
                    this.expireSession('Developer tools access attempted');
                    return false;
                }
                
                // Ctrl+U (View Source)
                if (e.ctrlKey && e.key === 'u') {
                    e.preventDefault();
                    this.expireSession('View source attempted');
                    return false;
                }
                
                // Ctrl+S (Save Page)
                if (e.ctrlKey && e.key === 's') {
                    e.preventDefault();
                    this.expireSession('Save page attempted');
                    return false;
                }

                // Screenshot attempts: PrintScreen
                if (e.key && e.key.toLowerCase() === 'printscreen') {
                    e.preventDefault();
                    this.expireSession('Screenshot detected (PrintScreen)');
                    return false;
                }

                // Screenshot attempts: Win + Shift + S (Snipping Tool)
                // Some browsers expose Windows key as metaKey
                if (e.shiftKey && e.metaKey && (e.key && e.key.toLowerCase() === 's')) {
                    e.preventDefault();
                    this.expireSession('Screenshot detected (Win+Shift+S)');
                    return false;
                }
            }
        });

        // Detect visibility changes (tab switch, minimize)
        document.addEventListener('visibilitychange', () => {
            if (sessionActive && document.hidden) {
                this.expireSession('Tab switched or window minimized');
            }
        });

        // Detect window blur (focus lost)
        window.addEventListener('blur', () => {
            if (sessionActive && this.isFullscreen) {
                this.expireSession('Window lost focus during fullscreen');
            }
        });

        // Fullscreen change detection
        document.addEventListener('fullscreenchange', () => {
            this.handleFullscreenChange();
        });
        
        document.addEventListener('webkitfullscreenchange', () => {
            this.handleFullscreenChange();
        });
        
        document.addEventListener('mozfullscreenchange', () => {
            this.handleFullscreenChange();
        });
    }

    handleFullscreenChange() {
        const isCurrentlyFullscreen = !!(
            document.fullscreenElement ||
            document.webkitFullscreenElement ||
            document.mozFullScreenElement
        );

        if (sessionActive && this.isFullscreen && !isCurrentlyFullscreen) {
            // User exited fullscreen during active session
            this.expireSession('Exited fullscreen mode');
        }

        this.isFullscreen = isCurrentlyFullscreen;
        this.updateFullscreenButton();
    }

    updateFullscreenButton() {
        const fullscreenBtn = document.getElementById('fullscreenBtn');
        if (fullscreenBtn) {
            fullscreenBtn.textContent = this.isFullscreen ? '🔲 Exit Fullscreen' : '🔳 Enter Fullscreen';
        }
    }

    expireSession(reason) {
        if (this.sessionExpired) return; // Prevent multiple calls
        
        this.sessionExpired = true;
        console.log(`Session expired: ${reason}`);
        
        // Stop video playback
        const video = document.getElementById('videoPlayer');
        if (video) {
            video.pause();
            video.src = '';
        }

        // Destroy HLS instance
        if (hls) {
            hls.destroy();
            hls = null;
        }

        // Expire token on server
        if (currentToken) {
            this.expireTokenOnServer(currentToken);
        }

        // Update UI
        this.updateSessionStatus('Expired', reason);
        this.showErrorModal(`Session expired: ${reason}`);
        
        // Reset session variables
        sessionActive = false;
        currentToken = null;
        currentVideoId = null;
        
        // Clear timers
        if (tokenExpiryTimer) {
            clearTimeout(tokenExpiryTimer);
            tokenExpiryTimer = null;
        }
        
        if (visibilityCheckInterval) {
            clearInterval(visibilityCheckInterval);
            visibilityCheckInterval = null;
        }

        // Redirect to home to "close the link" effect
        try {
            setTimeout(() => {
                window.location.replace('/');
            }, 300);
        } catch {}
    }

    async expireTokenOnServer(token) {
        try {
            await fetch('/expire_token', {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json',
                },
                body: JSON.stringify({ token: token })
            });
        } catch (error) {
            console.error('Failed to expire token on server:', error);
        }
    }

    updateSessionStatus(status, reason = '') {
        const statusElement = document.getElementById('sessionStatus');
        if (statusElement) {
            statusElement.textContent = status;
            statusElement.className = status.toLowerCase();
            
            if (reason) {
                statusElement.title = reason;
            }
        }
    }

    showErrorModal(message) {
        const modal = document.getElementById('errorModal');
        const messageElement = document.getElementById('errorMessage');
        
        if (modal && messageElement) {
            messageElement.textContent = message;
            modal.style.display = 'flex';
        }
    }
}

// Initialize security manager
const securityManager = new SecurityManager();

// Video player management
class VideoPlayer {
    constructor() {
        this.video = document.getElementById('videoPlayer');
        this.setupVideoEvents();
    }

    setupVideoEvents() {
        if (!this.video) return;

        this.video.addEventListener('loadstart', () => {
            console.log('Video loading started');
        });

        this.video.addEventListener('canplay', () => {
            console.log('Video can start playing');
            this.hideLoading();
        });

        this.video.addEventListener('error', (e) => {
            console.error('Video error:', e);
            this.hideLoading();
            securityManager.expireSession('Video playback error');
        });

        this.video.addEventListener('play', () => {
            if (sessionActive && !securityManager.isFullscreen) {
                // Force fullscreen when video starts playing
                this.enterFullscreen();
            }
        });
    }

    async loadVideo(videoId, token, playlistUrl) {
        this.showLoading();
        
        try {
            if (Hls.isSupported()) {
                // Use HLS.js for browsers that support it
                hls = new Hls({
                    debug: false,
                    enableWorker: true,
                    lowLatencyMode: false,
                });

                hls.loadSource(playlistUrl);
                hls.attachMedia(this.video);

                hls.on(Hls.Events.MANIFEST_PARSED, () => {
                    console.log('HLS manifest parsed successfully');
                    this.hideLoading();
                });

                hls.on(Hls.Events.ERROR, (event, data) => {
                    console.error('HLS error:', data);
                    this.hideLoading();
                    
                    if (data.fatal) {
                        securityManager.expireSession('HLS streaming error');
                    }
                });

            } else if (this.video.canPlayType('application/vnd.apple.mpegurl')) {
                // Native HLS support (Safari)
                this.video.src = playlistUrl;
                this.hideLoading();
            } else {
                throw new Error('HLS not supported in this browser');
            }

        } catch (error) {
            console.error('Failed to load video:', error);
            this.hideLoading();
            securityManager.expireSession('Failed to load video');
        }
    }

    enterFullscreen() {
        const playerSection = document.getElementById('videoPlayerSection');
        
        if (playerSection.requestFullscreen) {
            playerSection.requestFullscreen();
        } else if (playerSection.webkitRequestFullscreen) {
            playerSection.webkitRequestFullscreen();
        } else if (playerSection.mozRequestFullScreen) {
            playerSection.mozRequestFullScreen();
        }
    }

    exitFullscreen() {
        if (document.exitFullscreen) {
            document.exitFullscreen();
        } else if (document.webkitExitFullscreen) {
            document.webkitExitFullscreen();
        } else if (document.mozCancelFullScreen) {
            document.mozCancelFullScreen();
        }
    }

    showLoading() {
        const overlay = document.getElementById('loadingOverlay');
        if (overlay) {
            overlay.style.display = 'flex';
        }
    }

    hideLoading() {
        const overlay = document.getElementById('loadingOverlay');
        if (overlay) {
            overlay.style.display = 'none';
        }
    }
}

// Initialize video player
const videoPlayer = new VideoPlayer();

// API functions
async function requestVideoAccess(videoId) {
    try {
        videoPlayer.showLoading();
        
        const response = await fetch(`/generate_token/${videoId}`, {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json',
            },
            body: JSON.stringify({
                user_id: 'user_' + Date.now() // Simple user ID generation
            })
        });

        if (!response.ok) {
            throw new Error(`HTTP error! status: ${response.status}`);
        }

        const data = await response.json();
        
        // Store token and video info
        currentToken = data.token;
        currentVideoId = videoId;
        sessionActive = true;
        securityManager.sessionExpired = false;

        // Update UI
        showVideoPlayer(videoId, data);
        
        // Start session monitoring
        startSessionMonitoring(data.expires_in_minutes);
        
        // Load and play video
        await videoPlayer.loadVideo(videoId, data.token, data.playlist_url);

    } catch (error) {
        console.error('Failed to request video access:', error);
        videoPlayer.hideLoading();
        alert('Failed to load video. Please try again.');
    }
}

function showVideoPlayer(videoId, tokenData) {
    // Hide video selection
    document.getElementById('videoSelection').style.display = 'none';
    
    // Show video player
    document.getElementById('videoPlayerSection').style.display = 'block';
    
    // Update video title
    document.getElementById('currentVideoTitle').textContent = `Video: ${videoId}`;
    
    // Update session info
    securityManager.updateSessionStatus('Active');
    
    const expiryTime = new Date(Date.now() + (tokenData.expires_in_minutes * 60 * 1000));
    document.getElementById('tokenExpiry').textContent = expiryTime.toLocaleTimeString();

    // Update watermark with basic session info
    const wm = document.getElementById('videoWatermark');
    if (wm) {
        const now = new Date();
        wm.textContent = `DynamiProject • ${'user_' + Date.now()} • ${now.toLocaleTimeString()}`;
    }
}

function startSessionMonitoring(expiryMinutes) {
    // Set up token expiry timer
    tokenExpiryTimer = setTimeout(() => {
        securityManager.expireSession('Token expired');
    }, expiryMinutes * 60 * 1000);

    // Set up periodic visibility checks
    visibilityCheckInterval = setInterval(() => {
        if (sessionActive && document.hidden) {
            securityManager.expireSession('Tab hidden during session');
        }
    }, 1000);
}

function goBackToSelection() {
    // Clean up current session
    if (sessionActive) {
        securityManager.expireSession('User returned to selection');
    }
    
    // Reset UI
    document.getElementById('videoPlayerSection').style.display = 'none';
    document.getElementById('videoSelection').style.display = 'block';
    
    // Clear video
    const video = document.getElementById('videoPlayer');
    if (video) {
        video.pause();
        video.src = '';
    }
    
    // Destroy HLS
    if (hls) {
        hls.destroy();
        hls = null;
    }
    
    // Exit fullscreen if active
    if (securityManager.isFullscreen) {
        videoPlayer.exitFullscreen();
    }
}

function closeErrorModal() {
    const modal = document.getElementById('errorModal');
    if (modal) {
        modal.style.display = 'none';
    }
}

// Fullscreen button handler
document.addEventListener('DOMContentLoaded', () => {
    const fullscreenBtn = document.getElementById('fullscreenBtn');
    if (fullscreenBtn) {
        fullscreenBtn.addEventListener('click', () => {
            if (securityManager.isFullscreen) {
                videoPlayer.exitFullscreen();
            } else {
                videoPlayer.enterFullscreen();
            }
        });
    }
});

// Prevent common bypass attempts
window.addEventListener('beforeunload', (e) => {
    if (sessionActive) {
        securityManager.expireSession('Page unload detected');
    }
});

// Additional security: Detect developer tools
let devtools = {
    open: false,
    orientation: null
};

const threshold = 160;

setInterval(() => {
    if (sessionActive && 
        (window.outerHeight - window.innerHeight > threshold || 
         window.outerWidth - window.innerWidth > threshold)) {
        
        if (!devtools.open) {
            devtools.open = true;
            securityManager.expireSession('Developer tools detected');
        }
    } else {
        devtools.open = false;
    }
}, 500);

console.log('DynamiProject Security System Initialized');
console.log('⚠️  This video player includes advanced security features');
console.log('📹 Videos can only be watched in fullscreen mode');
console.log('🔒 Sessions expire automatically on suspicious activity');
