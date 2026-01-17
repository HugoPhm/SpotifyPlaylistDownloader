import os
import threading
import time
import re
import tkinter as tk
from tkinter import ttk, filedialog, scrolledtext, messagebox
from concurrent.futures import ThreadPoolExecutor
from dotenv import load_dotenv
import spotipy
from spotipy.oauth2 import SpotifyClientCredentials
import yt_dlp

load_dotenv()

# --- FIX 1: LOAD DEFAULT LOCATION GLOBAL VAR ---
# This will try to get the path from .env, or default to current folder if missing
DEFAULT_OUTPUT_LOCATION = os.getenv("DEFAULT_OUTPUT_LOCATION", os.getcwd())

class SpotifyManager:
    def __init__(self, client_id, client_secret, output_folder, retries, overwrite_mode, target_format, log_callback, progress_callback):
        self.base_folder = output_folder
        self.retries = retries
        self.overwrite_mode = overwrite_mode
        self.target_format = target_format 
        self.log = log_callback
        self.increment_progress = progress_callback
        self.stop_signal = False
        self.failed_songs = [] 

        try:
            self.sp = spotipy.Spotify(auth_manager=SpotifyClientCredentials(
                client_id=client_id,
                client_secret=client_secret
            ))
            self.log("Success: Connected to Spotify API.")
        except Exception as e:
            self.log(f"Error: Spotify connection failed. {e}")
            self.sp = None

    def sanitize_filename(self, name):
        return "".join([c for c in name if c.isalpha() or c.isdigit() or c in (' ', '-', '_')]).rstrip()

    def get_collection_data(self, link):
        if not self.sp: return None, []

        match = re.search(r"(album|playlist)[:/]([a-zA-Z0-9]+)", link)
        if not match:
            self.log(f"Error: Could not parse link.")
            return None, []

        link_type = match.group(1)
        collection_id = match.group(2)
        collection_name = "Unknown"
        clean_tracks = []

        try:
            if link_type == "playlist":
                meta = self.sp.playlist(collection_id, fields="name")
                collection_name = meta['name']
                results = self.sp.playlist_tracks(collection_id)
                tracks = results['items']
                while results['next']:
                    results = self.sp.next(results)
                    tracks.extend(results['items'])
                
                for item in tracks:
                    if item and item.get('track'):
                        t = item['track']
                        clean_tracks.append((t['artists'][0]['name'], t['name']))

            elif link_type == "album":
                meta = self.sp.album(collection_id)
                collection_name = meta['name']
                results = self.sp.album_tracks(collection_id)
                tracks = results['items']
                while results['next']:
                    results = self.sp.next(results)
                    tracks.extend(results['items'])
                
                for t in tracks:
                    clean_tracks.append((t['artists'][0]['name'], t['name']))

            self.log(f"Found {len(clean_tracks)} tracks in '{collection_name}'")
            return collection_name, clean_tracks

        except Exception as e:
            self.log(f"Error fetching data: {e}")
            return None, []

    def download_song(self, song_data):
        artist, title, subfolder = song_data
        start_time = time.time()
        
        target_folder = os.path.join(self.base_folder, self.sanitize_filename(subfolder))
        os.makedirs(target_folder, exist_ok=True)
        
        filename = self.sanitize_filename(f"{artist} - {title}")
        ext = self.target_format 
        filepath = os.path.join(target_folder, f"{filename}.{ext}")

        # Basic duplicate check (Backup for the pre-calculation logic)
        if os.path.exists(filepath):
            if self.overwrite_mode:
                self.log(f"Overwriting: {filename}")
            else:
                original_name = filename
                counter = 1
                while os.path.exists(filepath):
                    filename = f"{original_name} ({counter})"
                    filepath = os.path.join(target_folder, f"{filename}.{ext}")
                    counter += 1
                self.log(f"Duplicate found! Renaming to: {filename}")

        def status_hook(d):
            if d['status'] == 'finished':
                if self.target_format == 'mp3':
                    self.log(f"Converting: {filename}...")
                else:
                    self.log(f"Finalizing: {filename}...")

        def filter_duration(info, *, incomplete):
            duration = info.get('duration')
            if duration and duration > 600:
                return 'Video is too long (Likely a loop/mix)'

        search_queries = [
            f"{artist} - {title} audio",
            f"{artist} - {title} lyrics",
            f"{artist} - {title} official video"
        ]
        
        attempts = min(self.retries, len(search_queries))

        for attempt in range(attempts):
            if self.stop_signal: return

            query = search_queries[attempt]
            
            common_opts = {
                'outtmpl': os.path.join(target_folder, f"{filename}.%(ext)s"),
                'quiet': True, 'no_warnings': True, 'noplaylist': True,
                'default_search': 'ytsearch',
                'progress_hooks': [status_hook],
                'match_filter': filter_duration,
                'force_overwrites': True,
                'no_continue': True,
            }

            if self.target_format == 'm4a':
                ydl_opts = {
                    **common_opts,
                    'format': 'bestaudio[ext=m4a]',
                    'postprocessors': [],
                }
            else:
                ydl_opts = {
                    **common_opts,
                    'format': 'bestaudio/best',
                    'postprocessors': [{
                        'key': 'FFmpegExtractAudio',
                        'preferredcodec': 'mp3',
                        'preferredquality': '192',
                    }],
                }

            try:
                with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                    ydl.download([query])
                
                duration = time.time() - start_time
                self.log(f"Done: {filename} [{duration:.1f}s]")
                self.increment_progress() 
                return
            except Exception as e:
                time.sleep(1)
        
        duration = time.time() - start_time
        self.log(f"FAILED: {filename} (after {duration:.1f}s)")
        self.failed_songs.append(f"{artist} - {title}")
        self.increment_progress()

class App:
    def __init__(self, root):
        self.root = root
        self.root.title("Spotify Multi-Threaded Downloader")
        self.root.geometry("650x780") 

        self.playlist_url = tk.StringVar()
        
        # --- FIX 2: APPLY DEFAULT TO GUI ---
        # We use the global variable here so the GUI starts with the correct path
        self.output_path = tk.StringVar(value=DEFAULT_OUTPUT_LOCATION)
        
        self.client_id = tk.StringVar(value=os.getenv("SPOTIPY_CLIENT_ID", ""))
        self.client_secret = tk.StringVar(value=os.getenv("SPOTIPY_CLIENT_SECRET", ""))
        self.retry_count = tk.IntVar(value=3)
        self.overwrite_var = tk.BooleanVar(value=False)
        self.format_var = tk.StringVar(value="m4a") 
        self.status_var = tk.StringVar(value="Ready")
        
        self.timer_var = tk.StringVar(value="00:00")
        self.is_running = False
        self.start_timestamp = 0
        self.completed_count = 0
        self.total_count = 0

        self.build_ui()

    def build_ui(self):
        # API Keys
        frame_api = ttk.LabelFrame(self.root, text="Spotify Credentials", padding=10)
        frame_api.pack(fill="x", padx=10, pady=5)
        ttk.Label(frame_api, text="ID:").grid(row=0, column=0)
        ttk.Entry(frame_api, textvariable=self.client_id, width=30).grid(row=0, column=1, padx=5)
        ttk.Label(frame_api, text="Secret:").grid(row=0, column=2)
        ttk.Entry(frame_api, textvariable=self.client_secret, show="*", width=30).grid(row=0, column=3, padx=5)

        # Settings
        frame_sets = ttk.LabelFrame(self.root, text="Settings", padding=10)
        frame_sets.pack(fill="x", padx=10, pady=5)
        
        ttk.Label(frame_sets, text="Link:").grid(row=0, column=0, sticky="w")
        ttk.Entry(frame_sets, textvariable=self.playlist_url, width=60).grid(row=0, column=1, columnspan=2, padx=5, pady=5)
        
        ttk.Label(frame_sets, text="Output:").grid(row=1, column=0, sticky="w")
        ttk.Entry(frame_sets, textvariable=self.output_path, width=45).grid(row=1, column=1, sticky="w", padx=5)
        ttk.Button(frame_sets, text="Browse", command=self.browse).grid(row=1, column=2, sticky="e")
        
        # Row 2: Overwrite + Format Selection
        frame_opts = ttk.Frame(frame_sets)
        frame_opts.grid(row=2, column=1, sticky="w", pady=5)
        
        ttk.Checkbutton(frame_opts, text="Force Overwrite (Don't Rename)", variable=self.overwrite_var).pack(side="left", padx=(0, 20))
        
        ttk.Label(frame_opts, text="Format:").pack(side="left")
        ttk.Radiobutton(frame_opts, text="M4A (Fast)", variable=self.format_var, value="m4a").pack(side="left", padx=5)
        ttk.Radiobutton(frame_opts, text="MP3 (Slow)", variable=self.format_var, value="mp3").pack(side="left", padx=5)

        # Progress Section
        frame_prog = ttk.LabelFrame(self.root, text="Progress", padding=10)
        frame_prog.pack(fill="x", padx=10, pady=5)
        
        frame_status_line = ttk.Frame(frame_prog)
        frame_status_line.pack(fill="x")
        self.lbl_status = ttk.Label(frame_status_line, textvariable=self.status_var, font=("Arial", 10, "bold"))
        self.lbl_status.pack(side="left")
        self.lbl_timer = ttk.Label(frame_status_line, textvariable=self.timer_var, font=("Courier", 12))
        self.lbl_timer.pack(side="right")

        self.progress = ttk.Progressbar(frame_prog, orient="horizontal", length=100, mode="determinate")
        self.progress.pack(fill="x", pady=5)

        self.btn_start = ttk.Button(self.root, text="Start Download (Parallel)", command=self.start_thread)
        self.btn_start.pack(pady=5)

        # Logs
        self.log_area = scrolledtext.ScrolledText(self.root, height=12)
        self.log_area.pack(fill="both", expand=True, padx=10, pady=5)

    def browse(self):
        f = filedialog.askdirectory()
        if f: self.output_path.set(f)

    def log(self, msg):
        self.root.after(0, lambda: self._insert_log(msg))

    def _insert_log(self, msg):
        self.log_area.insert(tk.END, msg + "\n")
        self.log_area.see(tk.END)

    def increment_global_progress(self):
        self.completed_count += 1
        percentage = (self.completed_count / self.total_count) * 100
        msg = f"Completed {self.completed_count}/{self.total_count}"
        self.root.after(0, lambda: self.status_var.set(msg))
        self.root.after(0, lambda: self.progress.configure(value=percentage))

    def update_timer(self):
        if self.is_running:
            elapsed = int(time.time() - self.start_timestamp)
            minutes = elapsed // 60
            seconds = elapsed % 60
            self.timer_var.set(f"{minutes:02}:{seconds:02}")
            self.root.after(1000, self.update_timer)

    def start_thread(self):
        if not self.client_id.get():
            self.log("Error: Missing Client ID")
            return
        
        self.btn_start.config(state="disabled")
        self.is_running = True
        self.start_timestamp = time.time()
        self.update_timer()

        threading.Thread(target=self.run, daemon=True).start()

    def run(self):
        self.completed_count = 0
        self.progress['value'] = 0

        manager = SpotifyManager(
            self.client_id.get(), self.client_secret.get(), self.output_path.get(),
            self.retry_count.get(), self.overwrite_var.get(), self.format_var.get(), 
            self.log, self.increment_global_progress
        )

        name, tracks = manager.get_collection_data(self.playlist_url.get())
        
        if tracks:
            self.total_count = len(tracks)
            self.log(f"--- Starting Parallel Download ({self.total_count} songs) [Format: {self.format_var.get().upper()}] ---")

            # --- FIX 3: RESTORE THE DUPLICATE PRE-CALCULATION ---
            # This ensures "Safe and Sound" and "Safe and Sound (1)" are assigned BEFORE threads start
            # preventing the 89 vs 91 issue.
            download_tasks = []
            seen_filenames = {} 

            for artist, title in tracks:
                safe_artist = manager.sanitize_filename(artist)
                safe_title = manager.sanitize_filename(title)
                base_name = f"{safe_artist} - {safe_title}"
                
                if base_name in seen_filenames:
                    seen_filenames[base_name] += 1
                    # Pass "Title (1)" to the downloader
                    new_title = f"{title} ({seen_filenames[base_name]})"
                    download_tasks.append((artist, new_title, name))
                else:
                    seen_filenames[base_name] = 0
                    download_tasks.append((artist, title, name))
            # ---------------------------------------------------

            with ThreadPoolExecutor(max_workers=4) as executor:
                executor.map(manager.download_song, download_tasks)
            
            failed_count = len(manager.failed_songs)
            success_count = self.total_count - failed_count
            
            summary_msg = f"--- FINISHED: {success_count} Success, {failed_count} Failed ---, total time: {self.timer_var.get()}"
            self.status_var.set(summary_msg)
            self.log(summary_msg)

            if failed_count > 0:
                self.log("!!! FAILED SONGS !!!")
                for song in manager.failed_songs:
                    self.log(f"X {song}")
                error_msg = "The following songs failed (Ghost Download or Blocked):\n" + "\n".join(manager.failed_songs)
                self.root.after(0, lambda: tk.messagebox.showwarning("Download Errors", error_msg))
            
        self.is_running = False
        self.root.after(0, lambda: self.btn_start.config(state="normal"))

if __name__ == "__main__":
    root = tk.Tk()
    app = App(root)
    root.mainloop()