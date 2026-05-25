"""
lan_share.py
Simple local network file share server.
Requirements:
    pip install flask zeroconf
Run:
    python lan_share.py
Open from another device (same network):
    http://<PC_IP>:5000/  or  http://<hostname>.local:5000/
"""

import os
import sys
import threading
from pathlib import Path
from urllib.parse import quote

from flask import Flask, request, send_from_directory, redirect, url_for, render_template_string, jsonify, abort
from werkzeug.utils import secure_filename
import time

try:
    from zeroconf import Zeroconf, ServiceInfo
    ZEROCONF_AVAILABLE = True
except Exception:
    ZEROCONF_AVAILABLE = False

APP_PORT = 5000
SHARE_DIR = Path.cwd() / "shared"
SHARE_DIR.mkdir(exist_ok=True)
CHAT_MESSAGES = []  

app = Flask(__name__, static_url_path="/static")
app.config['MAX_CONTENT_LENGTH'] = 4 * 1024 * 1024 * 1024  

INDEX_HTML = """
<!doctype html>
<html>
<head>
  <meta charset="utf-8">
  <title>LAN Share</title>
  <meta name="viewport" content="width=device-width,initial-scale=1">
  <style>
    body { font-family: Arial, sans-serif; max-width:900px; margin: 2rem auto; padding: 0 1rem;}
    h1 { margin-bottom: .2rem; }
    #drop { border: 2px dashed #ccc; padding: 2rem; text-align:center; margin-bottom: 1rem; }
    #filelist { margin-top: 1rem; }
    table { width:100%; border-collapse: collapse; }
    th, td { text-align:left; padding:8px; border-bottom: 1px solid #eee; }
    .small { font-size:0.9rem; color:#666; }
    .btn { display:inline-block; padding:.4rem .6rem; background:#eee; border-radius:4px; text-decoration:none; color:inherit; }
  </style>
</head>
<body>
  <h1>LAN Share</h1>
  <p class="small">Drop files below or click to pick files. Sharing folder: <code>{{share_dir}}</code></p>

  <div id="drop">Drop files here or <button id="pick">Choose files</button></div>
  <input type="file" id="fileinput" multiple style="display:none"/>

  <div id="status"></div>

  <div id="filelist">
    <h3>Files</h3>
    <table id="files-table">
      <thead><tr><th>Name</th><th>Size</th><th>Action</th></tr></thead>
      <tbody></tbody>
    </table>
  </div>
  <hr>


<h3>Chat</h3>
<div id="chatbox" style="
     border:1px solid #ccc; height:200px; overflow-y:scroll;
     padding:6px; margin-bottom:10px; background:#fafafa;">
</div>
<input id="chatname" placeholder="Your name"
       style="padding:5px; width:30%;" />
<input id="chatinput" placeholder="Type message…"
       style="padding:5px; width:50%;" />
<button id="sendchat">Send</button>


<script>
const drop = document.getElementById('drop');
const fileinput = document.getElementById('fileinput');
const pick = document.getElementById('pick');
const status = document.getElementById('status');
const tbody = document.querySelector('#files-table tbody');

pick.addEventListener('click', () => fileinput.click());
fileinput.addEventListener('change', (e)=> uploadFiles(e.target.files));

;['dragenter','dragover'].forEach(e=>{
  drop.addEventListener(e, (ev)=> { ev.preventDefault(); drop.style.background='#fafafa'; });
});
;['dragleave','drop'].forEach(e=>{
  drop.addEventListener(e, (ev)=> { ev.preventDefault(); drop.style.background=''; });
});
drop.addEventListener('drop', (ev)=> {
  const files = ev.dataTransfer.files;
  uploadFiles(files);
});

function showStatus(s, isError=false){
  status.innerText = s;
  status.style.color = isError ? 'red' : 'black';
}

async function uploadFiles(files){
  if(!files || files.length===0) return;
  const form = new FormData();
  for(let f of files) form.append('files', f, f.name);
  showStatus('Uploading...');
  try {
    let res = await fetch('/upload', {method:'POST', body: form});
    let json = await res.json();
    if(json.ok) {
      showStatus('Upload finished.');
      loadFileList();
    } else {
      showStatus('Upload failed: ' + (json.error || 'unknown'), true);
    }
  } catch(err){
    showStatus('Upload error: ' + err, true);
  }
}

async function loadFileList(){
  try {
    let res = await fetch('/list');
    let data = await res.json();
    tbody.innerHTML = '';
    for(let fi of data.files){
      const tr = document.createElement('tr');
      const nameTd = document.createElement('td');
      nameTd.textContent = fi.name;
      const sizeTd = document.createElement('td');
      sizeTd.textContent = fi.size_readable;
      const actionTd = document.createElement('td');
      const a = document.createElement('a');
      a.href = '/download/' + encodeURIComponent(fi.name);
      a.textContent = 'Download';
      a.className = 'btn';
      actionTd.appendChild(a);
      tr.appendChild(nameTd); tr.appendChild(sizeTd); tr.appendChild(actionTd);
      tbody.appendChild(tr);
    }
  } catch(err){
    console.error(err);
  }
}
loadFileList();

// ---- CHAT ---- //
const chatbox = document.getElementById("chatbox");
const chatinput = document.getElementById("chatinput");
const chatname = document.getElementById("chatname");
const sendchat = document.getElementById("sendchat");

async function loadChat(){
    let res = await fetch("/chat/messages");
    let json = await res.json();

    chatbox.innerHTML = "";
    for (let m of json.messages){
        let div = document.createElement("div");
        div.textContent = `[${m.sender}] ${m.text}`;
        chatbox.appendChild(div);
    }
    chatbox.scrollTop = chatbox.scrollHeight;
}

async function sendMessage(){
    const name = chatname.value.trim() || "User";
    const text = chatinput.value.trim();
    if (!text) return;

    await fetch("/chat/send", {
        method: "POST",
        headers: {"Content-Type":"application/json"},
        body: JSON.stringify({sender: name, text: text})
    });
    chatinput.value = "";
    loadChat();
}

sendchat.addEventListener("click", sendMessage);
chatinput.addEventListener("keypress", e=>{
    if (e.key==="Enter") sendMessage();
});

// Update chat every second
setInterval(loadChat, 1000);

</script>
</body>
</html>
"""

# Utils
def sizeof_fmt(num, suffix='B'):
    # human-readable file size
    for unit in ['','K','M','G','T','P']:
        if abs(num) < 1024.0:
            return "%3.1f %s%s" % (num, unit, suffix)
        num /= 1024.0
    return "%.1f %s%s" % (num, 'E', suffix)

# Routes
@app.route('/')
def index():
    return render_template_string(INDEX_HTML, share_dir=str(SHARE_DIR))

@app.route('/list')
def list_files():
    files = []
    for p in sorted(SHARE_DIR.iterdir(), key=lambda x: x.stat().st_mtime, reverse=True):
        if p.is_file():
            st = p.stat()
            files.append({
                'name': p.name,
                'size': st.st_size,
                'size_readable': sizeof_fmt(st.st_size),
                'mtime': st.st_mtime
            })
    return jsonify({'files': files})

@app.route('/download/<path:filename>')
def download(filename):
    safe = secure_filename(filename)
    fpath = SHARE_DIR / safe
    if not fpath.exists():
        abort(404)
    return send_from_directory(SHARE_DIR, safe, as_attachment=True)

@app.route('/upload', methods=['POST'])
def upload():
    if 'files' not in request.files and len(request.files)==0:
        return jsonify({'ok': False, 'error': 'No files provided'}), 400

    saved = []
    for key in request.files:
        fileobj = request.files.get(key)
        if not fileobj:
            continue
        filename = secure_filename(fileobj.filename) or 'uploaded'
        target = SHARE_DIR / filename
        # add suffix if file exists
        suffix = 1
        orig = filename
        while target.exists():
            name, ext = os.path.splitext(orig)
            filename = f"{name}({suffix}){ext}"
            target = SHARE_DIR / filename
            suffix += 1
        fileobj.save(target)
        saved.append(filename)
    return jsonify({'ok': True, 'saved': saved})

# messages
@app.route('/chat/messages')
def chat_messages():
    return jsonify({"messages": CHAT_MESSAGES})


@app.route('/chat/send', methods=['POST'])
def chat_send():
    data = request.json
    if not data or "text" not in data or "sender" not in data:
        return jsonify({"ok": False, "error": "Invalid"}), 400
    
    msg = {
        "sender": data["sender"][:50],
        "text": data["text"][:500],
        "time": time.time()
    }
    CHAT_MESSAGES.append(msg)
    
    # limit
    if len(CHAT_MESSAGES) > 200:
        CHAT_MESSAGES.pop(0)
    
    return jsonify({"ok": True})

# zeroconf
zc = None
zc_info = None
def start_zeroconf(port=APP_PORT, name="LAN-Share"):
    global zc, zc_info
    if not ZEROCONF_AVAILABLE:
        print("Zeroconf not available. Install with: pip install zeroconf")
        return
    desc = {'path': '/'}
    hostname = (os.uname().nodename if hasattr(os, 'uname') else os.getenv('COMPUTERNAME','lan-share')).encode('utf-8')
    service_name = f"{name}._http._tcp.local."
    try:
        import socket
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
    except Exception:
        ip = "127.0.0.1"
    info = ServiceInfo("_http._tcp.local.",
                       service_name,
                       addresses=[socket.inet_aton(ip)],
                       port=port,
                       properties=desc,
                       server=(socket.gethostname()+".local."))
    zc = Zeroconf()
    try:
        zc.register_service(info)
        zc_info = info
        print(f"Registered mDNS service {service_name} at {ip}:{port}")
    except Exception as e:
        print("Failed to register Zeroconf service:", e)

def stop_zeroconf():
    global zc, zc_info
    if zc and zc_info:
        try:
            zc.unregister_service(zc_info)
        except Exception:
            pass
        zc.close()
        zc = None

def run():
    if ZEROCONF_AVAILABLE:
        try:
            t = threading.Thread(target=start_zeroconf, args=(APP_PORT, "LANShare"), daemon=True)
            t.start()
        except Exception as e:
            print("Zeroconf thread error:", e)
    
    print("Starting server on 0.0.0.0:%d" % APP_PORT)
    print("Shared dir:", SHARE_DIR)
    print("Open on other device: http://<this_pc_ip>:%d/" % APP_PORT)
    try:
        app.run(host='0.0.0.0', port=APP_PORT, threaded=True)
    finally:
        stop_zeroconf()

if __name__ == '__main__':
    run()
