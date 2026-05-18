import os
import uuid
import random
import sys
import shutil
import zipfile
import threading
import subprocess
import json
import requests
import mimetypes
import base64
import re
import hashlib
import time
import io
from datetime import timedelta, datetime
from pathlib import Path
from urllib.parse import urlparse
from flask import Flask, render_template_string, request, redirect, url_for, session, jsonify, abort, Response
from werkzeug.security import generate_password_hash, check_password_hash
 
from Crypto.Cipher import AES
from Crypto.Util.Padding import pad
 
app = Flask(__name__)
app.secret_key = "VIRAJ_MASTER_SECURE_KEY_11"
app.permanent_session_lifetime = timedelta(days=30)
mimetypes.init()
 
UPLOAD_FOLDER     = os.path.abspath(os.path.join(os.getcwd(), 'vj_deployed_apps'))
APP_DB_FOLDER     = os.path.abspath(os.path.join(os.getcwd(), 'vj_app_databases'))
MC_SERVER_FOLDER  = os.path.abspath(os.path.join(os.getcwd(), 'vj_minecraft_nodes'))
SHARED_FILES_FOLDER = os.path.abspath(os.path.join(os.getcwd(), 'vj_shared_files'))
AD_IMAGES_FOLDER  = os.path.abspath(os.path.join(os.getcwd(), 'vj_ad_images'))
DATA_STORE_FILE   = os.path.abspath(os.path.join(os.getcwd(), 'datastore.json'))
 
for d in [UPLOAD_FOLDER, APP_DB_FOLDER, MC_SERVER_FOLDER, SHARED_FILES_FOLDER, AD_IMAGES_FOLDER]:
    os.makedirs(d, exist_ok=True)
 
VOLATILE_AES_KEY = hashlib.md5(b"viraj_ghost_proxy_key").digest()
MAX_CONCURRENT_USERS = 300
MAX_TOTAL_USERS = 1000
active_sessions = {}  # email -> last_active unix timestamp
 
DEFAULT_ADMIN_HASH = generate_password_hash("adminpassword")
if os.path.exists(DATA_STORE_FILE):
    try:
        with open(DATA_STORE_FILE, "r") as dbf:
            DATA_STORE = json.load(dbf)
    except:
        DATA_STORE = {"users": {"admin@outlook.vj": {"password": DEFAULT_ADMIN_HASH, "api_key": "vj_master", "banned": False, "role": "admin"}}, "active_servers": []}
else:
    DATA_STORE = {"users": {"admin@outlook.vj": {"password": DEFAULT_ADMIN_HASH, "api_key": "vj_master", "banned": False, "role": "admin"}}, "active_servers": []}
 
if "system_controls" not in DATA_STORE:
    DATA_STORE["system_controls"] = []
if "custom_settings" not in DATA_STORE:
    DATA_STORE["custom_settings"] = [
        {"id": "set_built_1", "key": "🔐 Cryptographic Storage Matrix", "value": "AES-CBC Mode Engaged"},
        {"id": "set_built_2", "key": "🧬 Volatile Key Identity Status", "value": "Seed Key: Loaded via md5 container"}
    ]
if "ad_config" not in DATA_STORE:
    DATA_STORE["ad_config"] = {
        "banner_enabled": True,
        "notif_enabled": True,
        "network_ads": [],
        "own_ads": [],
        "recaptcha_site_key": "",
        "recaptcha_secret_key": ""
    }
 
# Migrate existing users – ensure all fields exist
for _email, _ud in DATA_STORE["users"].items():
    if "role" not in _ud:
        _ud["role"] = "admin" if _email == "admin@outlook.vj" else "user"
    if "api_key_logs" not in _ud:
        _ud["api_key_logs"] = []
    if "api_key" not in _ud or not _ud["api_key"]:
        _ud["api_key"] = uuid.uuid4().hex[:16]
 
DATA_STORE["users"]["admin@outlook.vj"]["role"] = "admin"
 
def save_data_store():
    with open(DATA_STORE_FILE, "w") as dbf:
        json.dump(DATA_STORE, dbf, indent=4)
 
PUBLIC_TUNNEL_URL = ""
 
ANTI_FORENSIC_HEADERS = {
    "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0, post-check=0, pre-check=0",
    "Pragma": "no-cache",
    "Expires": "0",
    "Clear-Site-Data": '"cache", "cookies", "storage"',
    "X-Frame-Options": "DENY",
    "X-Content-Type-Options": "nosniff"
}
 
def encrypt_payload(raw_text, key):
    cipher = AES.new(key, AES.MODE_CBC, iv=key)
    padded = pad(raw_text.encode('utf-8', errors='ignore'), AES.block_size)
    return base64.b64encode(cipher.encrypt(padded)).decode('utf-8')
 
def is_owner(email):
    return email == "admin@outlook.vj"
 
def is_admin_user(email):
    return email == "admin@outlook.vj" or DATA_STORE["users"].get(email, {}).get("role") == "admin"
 
def is_staff_user(email):
    role = DATA_STORE["users"].get(email, {}).get("role", "user")
    return role in ["admin", "staff", "manager"] or email == "admin@outlook.vj"
 
def get_live_count():
    cutoff = time.time() - 300  # 5-minute window
    live = {k: v for k, v in active_sessions.items() if v > cutoff}
    active_sessions.clear()
    active_sessions.update(live)
    return len(active_sessions)
 
def verify_recaptcha_token(token):
    secret = DATA_STORE["ad_config"].get("recaptcha_secret_key", "")
    if not secret:
        return token == "dev_bypass"
    try:
        resp = requests.post("https://www.google.com/recaptcha/api/siteverify",
                             data={"secret": secret, "response": token}, timeout=5)
        return resp.json().get("success", False)
    except:
        return False
 
def get_all_enabled_ads():
    cfg = DATA_STORE["ad_config"]
    ads = []
    for ad in cfg.get("network_ads", []):
        if ad.get("enabled", True):
            ads.append({"type": "network", "id": ad["id"], "name": ad.get("name", ""), "script": ad.get("script_code", "")})
    for ad in cfg.get("own_ads", []):
        if ad.get("enabled", True):
            ads.append({"type": "own", "id": ad["id"], "title": ad.get("title", ""), "link": ad.get("link", ""), "img_id": ad["id"]})
    return ads
 
@app.before_request
def track_session_activity():
    if 'user' in session:
        active_sessions[session['user']] = time.time()
 
# ─────────────────────────────────────────────────────────
#  CINEMATIC OVERLAY  (unchanged)
# ─────────────────────────────────────────────────────────
CINEMATIC_OVERLAY = """
<div id="vj-cinematic-overlay" style="position:fixed; top:0; left:0; width:100vw; height:100vh; background:#04040a; z-index:9999999; display:flex; flex-direction:column; justify-content:center; align-items:center; font-family:'Courier New', monospace; overflow:hidden; transition: opacity 1.2s cubic-bezier(0.4, 0, 1, 1);">
    <div style="position:absolute; width:150%; height:150%; background: radial-gradient(circle, rgba(6,182,212,0.18) 0%, rgba(0,0,0,0) 70%); animation: vjNebula 5s infinite alternate ease-in-out;"></div>
    <div style="text-align:center; z-index:10; padding:35px; background: rgba(6, 6, 14, 0.85); border-radius: 20px; border: 1px solid rgba(34, 211, 238, 0.25); backdrop-filter: blur(16px); width: 90%; max-width: 440px; box-shadow: 0 20px 50px rgba(0,0,0,0.5);">
        <div id="vj-glow-logo" style="font-size:2.2rem; font-weight:900; color:#22d3ee; letter-spacing:0.3rem; text-shadow: 0 0 30px rgba(34,211,238,0.85); margin-bottom:8px;">VIRAJ'S SERVER</div>
        <div style="width:100%; height:3px; background:rgba(255,255,255,0.05); margin:15px auto; position:relative; overflow:hidden; border-radius:20px;">
            <div style="position:absolute; width:0%; height:100%; background:linear-gradient(90deg, #06b6d4, #10b981); border-radius:20px; animation: vjProgressBar 3.5s cubic-bezier(0.25, 1, 0.5, 1) forwards 0.5s;"></div>
        </div>
        <div id="vj-status-text" style="color:#06b6d4; font-size:0.65rem; font-weight:bold; letter-spacing:0.2rem; text-transform:uppercase;">ISOLATING VOLATILE CACHE DATA...</div>
    </div>
    <style>
        @keyframes vjNebula { 0% { transform: scale(1) rotate(0deg); opacity: 0.7; } 100% { transform: scale(1.15) rotate(4deg); opacity: 1; } }
        @keyframes vjProgressBar { 0% { width: 0%; } 100% { width: 100%; } }
    </style>
    <script>
        window.addEventListener('DOMContentLoaded', function() {
            setTimeout(function() { var t = document.getElementById('vj-status-text'); if(t){t.innerText="DECRYPTION FRAMEWORK DEPLOYED..."; t.style.color="#10b981";} }, 1500);
            setTimeout(function() {
                var o = document.getElementById('vj-cinematic-overlay');
                if(o) { o.style.opacity = '0'; setTimeout(function(){ o.remove(); }, 1200); }
            }, 3000);
        });
    </script>
</div>
"""
 
# ─────────────────────────────────────────────────────────
#  AD SYSTEM JAVASCRIPT BLOCK
# ─────────────────────────────────────────────────────────
def build_ad_js(banner_in_dash=False):
    cfg = DATA_STORE["ad_config"]
    banner_on = cfg.get("banner_enabled", True)
    notif_on  = cfg.get("notif_enabled", True)
    all_ads   = get_all_enabled_ads()
    ads_json  = json.dumps(all_ads)
    rcaptcha_key = cfg.get("recaptcha_site_key", "")
    own_ads_json = json.dumps([a for a in all_ads if a["type"] == "own"])
 
    banner_fill_js = ""
    if banner_in_dash and banner_on:
        banner_fill_js = """
        function vjFillBanners() {
            var slots = ['vj-banner-slot-1','vj-banner-slot-2'];
            var bannerAds = VJ_ADS.filter(function(a){ return a; });
            if (!bannerAds.length) return;
            slots.forEach(function(sid, idx){
                var el = document.getElementById(sid);
                if (!el) return;
                var ad = bannerAds[idx % bannerAds.length];
                if (ad.type === 'own') {
                    el.innerHTML = '<a href="'+(ad.link||'#')+'" target="_blank" style="display:block;text-align:center;"><img src="/ad_image/'+ad.img_id+'" style="max-width:100%;max-height:60px;border-radius:6px;object-fit:cover;" onerror="this.parentElement.parentElement.style.display=\'none\'"><div style="color:#64748b;font-size:9px;margin-top:2px;">Sponsored</div></a>';
                } else if (ad.type === 'network') {
                    el.innerHTML = '<div style="overflow:hidden;max-height:70px;">'+ad.script+'</div>';
                }
                el.style.display = 'block';
            });
        }
        // Rotate banner every random 15-60s
        function vjBannerRotate(){
            vjFillBanners();
            var next = (Math.random() * 45000 + 15000)|0;
            setTimeout(vjBannerRotate, next);
        }
        setTimeout(vjBannerRotate, 2000);
        """
 
    notif_js = ""
    if notif_on:
        notif_js = """
        var VJ_NOTIF_INDEX = 0;
        function vjShowNotifications(){
            if (!VJ_ADS.length) return;
            var shown = 0;
            var start = VJ_NOTIF_INDEX;
            var container = document.getElementById('vj-notif-container');
            if (!container) {
                container = document.createElement('div');
                container.id = 'vj-notif-container';
                container.style.cssText = 'position:fixed;bottom:20px;right:20px;z-index:9999998;display:flex;flex-direction:column-reverse;gap:10px;pointer-events:none;';
                document.body.appendChild(container);
            }
            for (var i = 0; i < 5 && i < VJ_ADS.length; i++) {
                (function(ad, delay){
                    setTimeout(function(){
                        var el = document.createElement('div');
                        el.style.cssText = 'pointer-events:all;background:#1e293b;border:1px solid #334155;border-radius:12px;padding:10px 14px;max-width:260px;box-shadow:0 8px 32px rgba(0,0,0,0.6);animation:vjSlideIn 0.35s ease;position:relative;cursor:pointer;';
                        var inner = '';
                        if (ad.type === 'own') {
                            inner = '<div style="display:flex;align-items:center;gap:8px;">'
                                  + '<img src="/ad_image/'+ad.img_id+'" style="width:52px;height:36px;object-fit:cover;border-radius:5px;" onerror="this.style.display=\'none\'">'
                                  + '<div><div style="color:#64748b;font-size:8px;font-weight:bold;text-transform:uppercase;">Sponsored</div>'
                                  + '<div style="color:#e2e8f0;font-size:11px;margin-top:1px;">'+( ad.title || 'Advertisement')+'</div></div>'
                                  + '<button onclick="this.parentElement.parentElement.remove()" style="position:absolute;top:5px;right:7px;background:none;border:none;color:#64748b;cursor:pointer;font-size:15px;line-height:1;">×</button></div>';
                            if (ad.link) el.onclick = function(ev){ if(ev.target.tagName!=='BUTTON') window.open(ad.link,'_blank'); };
                        } else if (ad.type === 'network') {
                            inner = '<div style="position:relative;"><button onclick="this.parentElement.parentElement.remove()" style="position:absolute;top:-2px;right:-2px;background:#334155;border:none;color:#94a3b8;cursor:pointer;font-size:11px;border-radius:50%;width:16px;height:16px;">×</button>'
                                  + '<div style="overflow:hidden;max-height:80px;padding-right:14px;">'+ad.script+'</div></div>';
                        }
                        el.innerHTML = inner;
                        container.appendChild(el);
                        setTimeout(function(){ if(el.parentElement) el.remove(); }, 9000);
                    }, delay);
                })(VJ_ADS[(start + i) % VJ_ADS.length], i * 600);
            }
            VJ_NOTIF_INDEX = (VJ_NOTIF_INDEX + 5) % Math.max(VJ_ADS.length, 1);
        }
        setInterval(vjShowNotifications, 20000);
        """
 
    return f"""
<style>
@keyframes vjSlideIn {{ from {{ opacity:0; transform:translateX(20px); }} to {{ opacity:1; transform:translateX(0); }} }}
</style>
<script>
var VJ_ADS = {ads_json};
var VJ_RCAPTCHA_KEY = "{rcaptcha_key}";
{banner_fill_js}
{notif_js}
</script>
"""
 
# ─────────────────────────────────────────────────────────
#  BASE LAYOUT
# ─────────────────────────────────────────────────────────
BASE_LAYOUT = """
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Control Center</title>
    <script src="https://cdn.tailwindcss.com"></script>
    {% if rcaptcha_site_key %}
    <script src="https://www.google.com/recaptcha/api.js" async defer></script>
    {% endif %}
</head>
<body class="bg-gray-900 text-gray-100 font-sans">
    <nav class="bg-gray-800 border-b border-gray-700 px-6 py-4 flex justify-between items-center">
        <h1 class="text-xl font-bold text-cyan-400 tracking-wider">VIRAJ'SERVERS CLUSTER v11.0</h1>
        {% if session.get('user') %}
        <div class="flex items-center gap-4">
            <span class="text-xs bg-gray-700 px-3 py-1.5 rounded text-gray-300 font-mono">{{ session['user'] }}</span>
            {% if user_role %}
            <span class="text-xs px-2 py-0.5 rounded font-bold
                {% if user_role == 'admin' %}bg-red-900 text-red-300 border border-red-700
                {% elif user_role == 'staff' %}bg-blue-900 text-blue-300 border border-blue-700
                {% elif user_role == 'manager' %}bg-purple-900 text-purple-300 border border-purple-700
                {% else %}bg-gray-700 text-gray-400 border border-gray-600{% endif %}">
                {{ user_role | upper }}
            </span>
            {% endif %}
            <a href="/logout" class="text-xs bg-red-600 hover:bg-red-500 px-3 py-1.5 rounded transition font-bold">Exit Console</a>
        </div>
        {% endif %}
    </nav>
 
    {% if session.get('user') %}
    <div class="flex flex-col md:flex-row min-h-[calc(100vh-73px)]">
        <!-- SIDEBAR -->
        <aside class="w-full md:w-80 bg-gray-800 border-r border-gray-700 p-4 flex flex-col gap-4 shrink-0">
            <div class="border-b border-gray-700 pb-2">
                <h2 class="text-cyan-400 text-sm md:text-xs font-bold uppercase tracking-wider flex items-center gap-2">⚙️ System Control</h2>
                <p class="text-xs md:text-[10px] text-gray-400 mt-1">Navigate main server operations by options &amp; modules.</p>
            </div>
            <div class="flex flex-col gap-1.5">
                <button onclick="switchDashboardTab('vj-core-dashboard')" class="text-left text-xs text-gray-200 hover:text-cyan-400 font-mono py-2.5 px-3 rounded-lg bg-gray-900/50 border border-gray-700 hover:border-cyan-500/40 transition flex items-center gap-2">
                    🖥️ Dashboard
                </button>
                <button onclick="switchDashboardTab('vj-settings-panel')" class="text-left text-xs text-gray-200 hover:text-cyan-400 font-mono py-2.5 px-3 rounded-lg bg-gray-900/50 border border-gray-700 hover:border-cyan-500/40 transition flex items-center gap-2">
                    🔧 System Settings
                </button>
                <button onclick="switchDashboardTab('vj-apikey-panel')" class="text-left text-xs text-gray-200 hover:text-cyan-400 font-mono py-2.5 px-3 rounded-lg bg-gray-900/50 border border-gray-700 hover:border-cyan-500/40 transition flex items-center gap-2">
                    🔑 API Key &amp; Logs
                </button>
 
                {% for ctrl in system_controls %}
                <button onclick="switchDashboardTab('ctrl-{{ ctrl.id }}')" class="text-left text-xs text-cyan-300 hover:text-cyan-400 font-mono py-2.5 px-3 rounded-lg bg-cyan-950/20 border border-cyan-900/40 hover:border-cyan-500/40 transition flex items-center gap-2">
                    ⚙️ {{ ctrl.name }}
                </button>
                {% endfor %}
            </div>
 
            <div class="mt-auto p-3 bg-gray-900/60 rounded-lg border border-gray-700 text-xs font-mono">
                <div class="text-gray-400">Live Users: <span class="text-emerald-400 font-bold">{{ live_count }}</span> / 300</div>
                <div class="text-gray-400 mt-1">Total Accounts: <span class="text-cyan-400 font-bold">{{ total_users }}</span></div>
            </div>
        </aside>
 
        <main class="flex-1 p-6 max-w-7xl w-full mx-auto overflow-y-auto">
            <div id="vj-workspace-panel" class="hidden bg-gray-950 rounded-xl border border-cyan-500/30 shadow-2xl overflow-hidden mb-6">
                <div class="bg-gray-900 px-4 py-2 border-b border-gray-800 flex justify-between items-center">
                    <span class="text-xs font-mono font-bold text-cyan-400">📄 SYSTEM WORKSPACE VIEWER</span>
                    <button onclick="document.getElementById('vj-workspace-panel').classList.add('hidden')" class="text-xs text-gray-400 hover:text-white font-mono font-bold bg-gray-800 px-2 py-0.5 rounded">CLOSE FRAME</button>
                </div>
                <iframe id="vj-workspace-iframe" class="w-full h-[500px] border-none bg-gray-900"></iframe>
            </div>
            __CONTENT__
        </main>
    </div>
    {% else %}
    <main class="p-6 max-w-7xl mx-auto">
        __CONTENT__
    </main>
    {% endif %}
 
    <script>
    function displayAssetInWorkspace(url) {
        switchDashboardTab('vj-core-dashboard');
        var panel = document.getElementById('vj-workspace-panel');
        var iframe = document.getElementById('vj-workspace-iframe');
        iframe.src = url;
        panel.classList.remove('hidden');
        panel.scrollIntoView({ behavior: 'smooth' });
    }
    function switchDashboardTab(tabId) {
        document.querySelectorAll('.vj-board-section').forEach(function(sec){ sec.classList.add('hidden'); });
        var t = document.getElementById(tabId);
        if (t) t.classList.remove('hidden');
    }
    </script>
    {{ ad_js | safe }}
</body>
</html>
"""
 
# ─────────────────────────────────────────────────────────
#  DASHBOARD CONTENT
# ─────────────────────────────────────────────────────────
DASHBOARD_CONTENT = """
<div id="vj-core-dashboard" class="vj-board-section space-y-6">
 
    <!-- Ghost Incognito Browser -->
    <div class="bg-gray-800 p-6 rounded-xl border border-cyan-500/30 shadow-xl">
        <h3 class="text-cyan-400 text-xs font-bold uppercase tracking-wider mb-1 flex items-center gap-2">⚡ Instant Ghost Incognito Browser</h3>
        <p class="text-xs text-gray-400 mb-1">Browse anonymously inside your encrypted vault terminal. <span class="text-amber-400">Note: Some sites block external proxy rendering — try different URLs if a site shows blank.</span></p>
        <div class="flex flex-col sm:flex-row gap-3">
            <input type="text" id="instant-ghost-url" placeholder="youtube.com" class="flex-1 bg-gray-900 border border-gray-700 rounded-lg px-4 py-2.5 text-sm text-white focus:outline-none focus:border-cyan-500 font-mono">
            <button onclick="launchInstantGhost()" class="bg-emerald-600 hover:bg-emerald-500 text-white font-bold px-6 py-2.5 rounded-lg text-xs transition uppercase tracking-wider shadow-md">Launch Vault Session</button>
        </div>
        <p class="text-[10px] text-gray-600 mt-2 font-mono">Ghost Tunnel Status: <span id="ghost-status-badge" class="text-amber-400">CHECKING...</span></p>
    </div>
 
    <div class="grid grid-cols-1 md:grid-cols-3 gap-6">
        <!-- Global Routing Endpoint -->
        <div class="bg-gray-800 p-6 rounded-xl border border-gray-700 shadow-lg flex flex-col">
            <h3 class="text-gray-400 text-xs font-bold uppercase tracking-wider mb-2">Global Routing Endpoint</h3>
            {% if public_url %}
                <a href="{{ current_root }}" target="_blank" class="text-emerald-400 hover:text-emerald-300 font-mono text-sm underline break-all font-bold text-left block">{{ public_url }} ↗</a>
            {% else %}
                <span class="text-amber-500 font-mono text-xs animate-pulse">⚡ Activating Public Core... Refresh page in 3s</span>
            {% endif %}
            <!-- BANNER AD SLOT 1 -->
            <div id="vj-banner-slot-1" class="mt-3 hidden min-h-[64px] rounded-lg overflow-hidden border border-gray-700/40 bg-gray-900/30 p-1.5"></div>
        </div>
 
        <!-- System Core Monitor -->
        <div class="bg-gray-800 p-6 rounded-xl border border-gray-700 shadow-lg flex flex-col">
            <h3 class="text-gray-400 text-xs font-bold uppercase tracking-wider mb-2">System Core Monitor</h3>
            <p class="text-3xl font-bold text-cyan-400 font-mono">ZERO TRACE VAULT</p>
            <p class="text-xs text-gray-400 mt-2">Active Frameworks: <span class="text-emerald-400 font-semibold">AES Hardware Matrix Live</span></p>
            <!-- BANNER AD SLOT 2 -->
            <div id="vj-banner-slot-2" class="mt-3 hidden min-h-[64px] rounded-lg overflow-hidden border border-gray-700/40 bg-gray-900/30 p-1.5"></div>
        </div>
 
        <!-- Deploy New Instances -->
        <div class="bg-gray-800 p-6 rounded-xl border border-gray-700 shadow-lg">
            <h3 class="text-gray-400 text-xs font-bold uppercase tracking-wider mb-3 text-cyan-400">Deploy New Instances</h3>
            {% if deploy_error %}
            <div class="bg-rose-900/40 border border-rose-700 rounded p-2 mb-3 text-xs text-rose-300">⚠️ {{ deploy_error }}</div>
            {% endif %}
            <form action="/deploy" method="POST" enctype="multipart/form-data" class="space-y-3">
                <div>
                    <input type="text" name="name" placeholder="Server Name (max 15 chars for users)" maxlength="{{ 15 if session.get('user') != 'admin@outlook.vj' else 100 }}" required class="w-full bg-gray-900 border border-gray-700 rounded-lg px-3 py-2 text-sm text-white focus:outline-none focus:border-cyan-500 font-mono">
                    {% if session.get('user') != 'admin@outlook.vj' %}
                    <p class="text-[10px] text-gray-500 mt-0.5 font-mono">Max 15 characters</p>
                    {% endif %}
                </div>
                <select name="type" id="server-type-select" onchange="toggleFileInput(this.value)" class="w-full bg-gray-900 border border-gray-700 rounded-lg px-3 py-2 text-sm text-white focus:outline-none focus:border-cyan-500 font-mono">
                    <option value="secure_tunnel">🔒 Ghost Tunnel (Custom Secure Browser Mode)</option>
                    <option value="website">🌐 Web Host (Universal File Asset Cluster)</option>
                </select>
                <div id="target-url-block" class="block">
                    <label class="block text-[11px] font-bold text-gray-400 uppercase mb-1">Target Website URL to Proxy Securely:</label>
                    <input type="text" name="target_url" placeholder="google.com" class="w-full bg-gray-900 border border-gray-700 rounded-lg px-3 py-2 text-sm text-white focus:outline-none focus:border-cyan-500 font-mono">
                </div>
                <div id="file-upload-block" class="hidden">
                    <label class="block text-[11px] font-bold text-gray-400 uppercase mb-1">Upload Project File:</label>
                    {% if session.get('user') != 'admin@outlook.vj' %}
                    <p class="text-[10px] text-amber-400 mb-1 font-mono">Users: .html / .css / .txt only — max 40MB</p>
                    {% endif %}
                    <input type="file" name="site_file" class="w-full text-xs text-gray-400 file:mr-4 file:py-1.5 file:px-3 file:rounded-lg file:border-0 file:text-xs file:font-semibold file:bg-cyan-600 file:text-white hover:file:bg-cyan-500 cursor-pointer">
                </div>
                <button type="submit" class="w-full bg-cyan-600 hover:bg-cyan-500 text-xs font-bold uppercase tracking-wider py-2.5 rounded-lg transition shadow-md">Provision Infrastructure</button>
            </form>
        </div>
    </div>
 
    <!-- Servers / Users Table -->
    <div class="bg-gray-800 rounded-xl border border-gray-700 shadow-xl overflow-hidden">
        {% if session.get('user') == 'admin@outlook.vj' or is_staff %}
        <!-- ADMIN / STAFF VIEW -->
        <div class="px-6 py-4 border-b border-gray-700 bg-gray-900 flex justify-between items-center">
            <h3 class="font-semibold text-sm text-cyan-400 uppercase tracking-wider">👥 Active Users Operational Database Matrix</h3>
        </div>
        <div class="overflow-x-auto">
            <table class="w-full text-left border-collapse">
                <thead>
                    <tr class="bg-gray-950 text-gray-400 text-xs uppercase tracking-wider font-semibold border-b border-gray-700">
                        <th class="px-5 py-3">User</th>
                        <th class="px-5 py-3">Role</th>
                        <th class="px-5 py-3">API Key</th>
                        <th class="px-5 py-3">Status</th>
                        <th class="px-5 py-3 text-right">Actions</th>
                    </tr>
                </thead>
                <tbody class="divide-y divide-gray-700 text-sm font-mono">
                    {% for usr_email, usr_data in global_users.items() %}
                    <tr class="hover:bg-gray-750 transition">
                        <td class="px-5 py-3 text-gray-200 font-bold text-xs">{{ usr_email }}</td>
                        <td class="px-5 py-3 text-xs">
                            <span class="px-2 py-0.5 rounded font-bold
                                {% if usr_data.get('role') == 'admin' %}bg-red-950 text-red-400 border border-red-800
                                {% elif usr_data.get('role') == 'staff' %}bg-blue-950 text-blue-400 border border-blue-800
                                {% elif usr_data.get('role') == 'manager' %}bg-purple-950 text-purple-400 border border-purple-800
                                {% else %}bg-gray-900 text-gray-400 border border-gray-700{% endif %}">
                                {{ (usr_data.get('role') or 'user') | upper }}
                            </span>
                        </td>
                        <td class="px-5 py-3 text-xs text-cyan-500 select-all font-mono">
                            {% if session.get('user') == 'admin@outlook.vj' %}
                            {{ usr_data.get('api_key', 'N/A') }}
                            {% else %}
                            ●●●●●●●●
                            {% endif %}
                        </td>
                        <td class="px-5 py-3">
                            {% if usr_data.get('banned') %}
                            <span class="bg-rose-950 border border-rose-800 px-2 py-0.5 rounded text-xs font-bold text-rose-400">🚫 BANNED</span>
                            {% else %}
                            <span class="bg-emerald-950 border border-emerald-800 px-2 py-0.5 rounded text-xs font-bold text-emerald-400">🟢 ACTIVE</span>
                            {% endif %}
                        </td>
                        <td class="px-5 py-3 text-right text-xs space-x-1">
                            {% if session.get('user') == 'admin@outlook.vj' and usr_email != 'admin@outlook.vj' %}
                            <!-- Role assignment -->
                            <form action="/admin/set_user_role" method="POST" class="inline-flex items-center gap-1">
                                <input type="hidden" name="email" value="{{ usr_email }}">
                                <select name="role" class="bg-gray-900 border border-gray-700 text-xs text-white rounded px-1 py-0.5 font-mono">
                                    <option value="user" {% if usr_data.get('role','user') == 'user' %}selected{% endif %}>User</option>
                                    <option value="staff" {% if usr_data.get('role') == 'staff' %}selected{% endif %}>Staff</option>
                                    <option value="manager" {% if usr_data.get('role') == 'manager' %}selected{% endif %}>Manager</option>
                                </select>
                                <button type="submit" class="bg-blue-700 hover:bg-blue-600 text-white font-bold px-2 py-0.5 rounded transition text-[10px]">Set</button>
                            </form>
                            {% endif %}
                            {% if usr_email != 'admin@outlook.vj' %}
                                {% if usr_data.get('banned') %}
                                <a href="/admin/unban_user/{{ usr_email }}" class="bg-emerald-600 hover:bg-emerald-500 text-white font-bold px-2 py-1 rounded transition">Unban</a>
                                {% else %}
                                <a href="/admin/ban_user/{{ usr_email }}" class="bg-amber-600 hover:bg-amber-500 text-white font-bold px-2 py-1 rounded transition">Ban</a>
                                {% endif %}
                            <a href="/admin/delete_user/{{ usr_email }}" onclick="return confirm('Permanently wipe this user?')" class="bg-rose-600 hover:bg-rose-500 text-white font-bold px-2 py-1 rounded transition">Delete</a>
                            {% endif %}
                        </td>
                    </tr>
                    {% endfor %}
                </tbody>
            </table>
        </div>
 
        <div class="p-6 bg-gray-900 border-t border-gray-700 space-y-8">
            <!-- System Controls -->
            <div>
                <h4 class="text-xs font-bold text-cyan-400 uppercase tracking-wider mb-3">🛠️ Configure System Control Options</h4>
                <div class="grid grid-cols-1 lg:grid-cols-3 gap-6">
                    <div class="bg-gray-800 p-4 rounded-xl border border-gray-700 shadow-md">
                        <span class="text-xs font-bold text-gray-300 block mb-2">➕ Add System Control Tab</span>
                        <form action="/admin/add_control" method="POST" class="space-y-3">
                            <input type="text" name="name" placeholder="Tab Title" required class="w-full bg-gray-900 border border-gray-700 rounded-lg px-3 py-2 text-xs text-white focus:outline-none focus:border-cyan-500 font-mono">
                            <textarea name="content" placeholder="Custom HTML Content" rows="3" required class="w-full bg-gray-900 border border-gray-700 rounded-lg px-3 py-2 text-xs text-white focus:outline-none focus:border-cyan-500 font-mono"></textarea>
                            <button type="submit" class="w-full bg-cyan-600 hover:bg-cyan-500 text-[11px] font-bold uppercase py-2 rounded transition">Mount New Tab</button>
                        </form>
                    </div>
                    <div class="bg-gray-800 p-4 rounded-xl border border-gray-700 lg:col-span-2 overflow-y-auto max-h-[280px]">
                        <span class="text-xs font-bold text-gray-300 block mb-2">📋 Existing System Controls</span>
                        {% if not system_controls %}<p class="text-xs text-gray-500 italic font-mono">No custom controllers yet.</p>{% endif %}
                        <div class="space-y-3">
                            {% for ctrl in system_controls %}
                            <div class="p-3 bg-gray-950 rounded border border-gray-800 flex flex-col md:flex-row justify-between items-start md:items-center gap-3">
                                <form action="/admin/edit_control/{{ ctrl.id }}" method="POST" class="flex-1 flex flex-col sm:flex-row gap-2 w-full">
                                    <input type="text" name="name" value="{{ ctrl.name }}" required class="bg-gray-900 border border-gray-700 rounded px-2 py-1 text-xs text-cyan-400 font-mono font-bold w-full sm:w-1/3">
                                    <input type="text" name="content" value="{{ ctrl.content }}" required class="flex-1 bg-gray-900 border border-gray-700 rounded px-2 py-1 text-xs text-gray-300 font-mono w-full">
                                    <button type="submit" class="bg-emerald-600 hover:bg-emerald-500 text-white text-[10px] font-bold px-3 py-1 rounded uppercase shrink-0">Save</button>
                                </form>
                                <a href="/admin/delete_control/{{ ctrl.id }}" onclick="return confirm('Delete this control?')" class="text-rose-400 text-xs bg-rose-950/40 px-2.5 py-1 rounded border border-rose-900/40 font-bold">Delete</a>
                            </div>
                            {% endfor %}
                        </div>
                    </div>
                </div>
            </div>
 
            <!-- Custom Settings -->
            <div>
                <h4 class="text-xs font-bold text-cyan-400 uppercase tracking-wider mb-3">⚙️ Configure System Settings</h4>
                <div class="grid grid-cols-1 lg:grid-cols-3 gap-6">
                    <div class="bg-gray-800 p-4 rounded-xl border border-gray-700 shadow-md">
                        <span class="text-xs font-bold text-gray-300 block mb-2">➕ Add Setting Entry</span>
                        <form action="/admin/add_setting" method="POST" class="space-y-3">
                            <input type="text" name="key" placeholder="Parameter Name" required class="w-full bg-gray-900 border border-gray-700 rounded-lg px-3 py-2 text-xs text-white focus:outline-none focus:border-cyan-500 font-mono">
                            <input type="text" name="value" placeholder="Parameter Value" required class="w-full bg-gray-900 border border-gray-700 rounded-lg px-3 py-2 text-xs text-white focus:outline-none focus:border-cyan-500 font-mono">
                            <button type="submit" class="w-full bg-cyan-600 hover:bg-cyan-500 text-[11px] font-bold uppercase py-2 rounded transition">Mount Setting</button>
                        </form>
                    </div>
                    <div class="bg-gray-800 p-4 rounded-xl border border-gray-700 lg:col-span-2 overflow-y-auto max-h-[280px]">
                        <span class="text-xs font-bold text-gray-300 block mb-2">📋 Settings Registry</span>
                        <div class="space-y-3">
                            {% for set in custom_settings %}
                            <div class="p-3 bg-gray-950 rounded border border-gray-800 flex flex-col md:flex-row justify-between items-start md:items-center gap-3">
                                <form action="/admin/edit_setting/{{ set.id }}" method="POST" class="flex-1 flex flex-col sm:flex-row gap-2 w-full">
                                    <input type="text" name="key" value="{{ set.key }}" required class="bg-gray-900 border border-gray-700 rounded px-2 py-1 text-xs text-cyan-400 font-mono font-bold w-full sm:w-1/3">
                                    <input type="text" name="value" value="{{ set.value }}" required class="flex-1 bg-gray-900 border border-gray-700 rounded px-2 py-1 text-xs text-gray-300 font-mono w-full">
                                    <button type="submit" class="bg-emerald-600 hover:bg-emerald-500 text-white text-[10px] font-bold px-3 py-1 rounded uppercase shrink-0">Save</button>
                                </form>
                                <a href="/admin/delete_setting/{{ set.id }}" onclick="return confirm('Delete setting?')" class="text-rose-400 text-xs bg-rose-950/40 px-2.5 py-1 rounded border border-rose-900/40 font-bold">Delete</a>
                            </div>
                            {% endfor %}
                        </div>
                    </div>
                </div>
            </div>
 
            <!-- ▌AD MANAGEMENT PANEL (admin only) -->
            {% if session.get('user') == 'admin@outlook.vj' %}
            <div>
                <h4 class="text-xs font-bold text-yellow-400 uppercase tracking-wider mb-3">💰 Ad Monetization Manager</h4>
 
                <!-- Toggle controls -->
                <div class="flex gap-4 mb-4 flex-wrap">
                    <form action="/admin/toggle_ad_system" method="POST" class="flex items-center gap-2">
                        <input type="hidden" name="type" value="banner">
                        <button type="submit" class="text-xs px-3 py-1.5 rounded font-bold border transition
                            {% if ad_config.banner_enabled %}bg-emerald-700 border-emerald-600 text-white{% else %}bg-gray-800 border-gray-600 text-gray-400{% endif %}">
                            🖼️ Banner Ads: {{ 'ON' if ad_config.banner_enabled else 'OFF' }}
                        </button>
                    </form>
                    <form action="/admin/toggle_ad_system" method="POST" class="flex items-center gap-2">
                        <input type="hidden" name="type" value="notif">
                        <button type="submit" class="text-xs px-3 py-1.5 rounded font-bold border transition
                            {% if ad_config.notif_enabled %}bg-emerald-700 border-emerald-600 text-white{% else %}bg-gray-800 border-gray-600 text-gray-400{% endif %}">
                            🔔 Notification Ads: {{ 'ON' if ad_config.notif_enabled else 'OFF' }}
                        </button>
                    </form>
                </div>
 
                <div class="grid grid-cols-1 lg:grid-cols-3 gap-6">
                    <!-- Add Network Ad -->
                    <div class="bg-gray-800 p-4 rounded-xl border border-yellow-900/40 shadow-md">
                        <span class="text-xs font-bold text-yellow-300 block mb-2">🌐 Add Network Ad (Adsterra, PropellerAds, etc.)</span>
                        <form action="/admin/add_network_ad" method="POST" class="space-y-2">
                            <input type="text" name="name" placeholder="Ad Name (e.g. Adsterra Banner)" required class="w-full bg-gray-900 border border-gray-700 rounded px-3 py-2 text-xs text-white focus:outline-none focus:border-yellow-500 font-mono">
                            <select name="ad_type" class="w-full bg-gray-900 border border-gray-700 rounded px-3 py-2 text-xs text-white font-mono">
                                <option value="adsterra">Adsterra</option>
                                <option value="propeller">PropellerAds</option>
                                <option value="google_adsense">Google AdSense</option>
                                <option value="media_net">Media.net</option>
                                <option value="other">Other Network</option>
                            </select>
                            <textarea name="script_code" placeholder="Paste full ad script/code here (from your ad network dashboard)" rows="4" required class="w-full bg-gray-900 border border-gray-700 rounded px-3 py-2 text-xs text-white focus:outline-none focus:border-yellow-500 font-mono"></textarea>
                            <button type="submit" class="w-full bg-yellow-600 hover:bg-yellow-500 text-[11px] font-bold uppercase py-2 rounded transition text-black">Add Network Ad</button>
                        </form>
                    </div>
 
                    <!-- Add Own Image Ad -->
                    <div class="bg-gray-800 p-4 rounded-xl border border-pink-900/40 shadow-md">
                        <span class="text-xs font-bold text-pink-300 block mb-2">🖼️ Upload Own Image Ad</span>
                        <form action="/admin/upload_own_ad" method="POST" enctype="multipart/form-data" class="space-y-2">
                            <input type="text" name="title" placeholder="Ad Title / Text" required class="w-full bg-gray-900 border border-gray-700 rounded px-3 py-2 text-xs text-white focus:outline-none focus:border-pink-500 font-mono">
                            <input type="url" name="link" placeholder="Click URL (https://...)" class="w-full bg-gray-900 border border-gray-700 rounded px-3 py-2 text-xs text-white focus:outline-none focus:border-pink-500 font-mono">
                            <input type="file" name="ad_image" accept="image/*" required class="w-full text-xs text-gray-400 file:mr-2 file:py-1.5 file:px-3 file:rounded file:border-0 file:text-xs file:font-semibold file:bg-pink-700 file:text-white cursor-pointer">
                            <button type="submit" class="w-full bg-pink-600 hover:bg-pink-500 text-[11px] font-bold uppercase py-2 rounded transition">Upload Ad Image</button>
                        </form>
                    </div>
 
                    <!-- Existing Ads List -->
                    <div class="bg-gray-800 p-4 rounded-xl border border-gray-700 overflow-y-auto max-h-[320px]">
                        <span class="text-xs font-bold text-gray-300 block mb-2">📋 Active Ads</span>
                        {% if not ad_config.network_ads and not ad_config.own_ads %}
                            <p class="text-xs text-gray-500 italic font-mono">No ads configured yet.</p>
                        {% endif %}
                        <div class="space-y-2">
                            {% for ad in ad_config.network_ads %}
                            <div class="p-2 bg-gray-950 rounded border border-gray-800 flex justify-between items-center">
                                <div>
                                    <div class="text-xs font-bold text-yellow-300 font-mono">🌐 {{ ad.name }}</div>
                                    <div class="text-[10px] text-gray-500">{{ ad.get('ad_type','other') | upper }}</div>
                                </div>
                                <div class="flex gap-1">
                                    <a href="/admin/toggle_ad/net/{{ ad.id }}" class="text-[10px] px-2 py-0.5 rounded font-bold border {% if ad.get('enabled',True) %}bg-emerald-900 border-emerald-700 text-emerald-300{% else %}bg-gray-800 border-gray-600 text-gray-500{% endif %}">{{ 'ON' if ad.get('enabled',True) else 'OFF' }}</a>
                                    <a href="/admin/delete_ad/net/{{ ad.id }}" onclick="return confirm('Delete ad?')" class="text-[10px] px-2 py-0.5 rounded font-bold bg-rose-950 border border-rose-800 text-rose-300">Del</a>
                                </div>
                            </div>
                            {% endfor %}
                            {% for ad in ad_config.own_ads %}
                            <div class="p-2 bg-gray-950 rounded border border-gray-800 flex justify-between items-center gap-2">
                                <div class="flex items-center gap-2 min-w-0">
                                    <img src="/ad_image/{{ ad.id }}" class="w-10 h-7 object-cover rounded" onerror="this.style.display='none'">
                                    <div class="min-w-0">
                                        <div class="text-xs font-bold text-pink-300 font-mono truncate">🖼️ {{ ad.title }}</div>
                                        {% if ad.link %}<div class="text-[10px] text-gray-500 truncate">{{ ad.link[:30] }}…</div>{% endif %}
                                    </div>
                                </div>
                                <div class="flex gap-1 shrink-0">
                                    <a href="/admin/toggle_ad/own/{{ ad.id }}" class="text-[10px] px-2 py-0.5 rounded font-bold border {% if ad.get('enabled',True) %}bg-emerald-900 border-emerald-700 text-emerald-300{% else %}bg-gray-800 border-gray-600 text-gray-500{% endif %}">{{ 'ON' if ad.get('enabled',True) else 'OFF' }}</a>
                                    <a href="/admin/delete_ad/own/{{ ad.id }}" onclick="return confirm('Delete ad?')" class="text-[10px] px-2 py-0.5 rounded font-bold bg-rose-950 border border-rose-800 text-rose-300">Del</a>
                                </div>
                            </div>
                            {% endfor %}
                        </div>
                    </div>
                </div>
 
                <!-- reCAPTCHA Configuration -->
                <div class="mt-4 bg-gray-800 p-4 rounded-xl border border-cyan-900/40">
                    <span class="text-xs font-bold text-cyan-300 block mb-3">🤖 Google reCAPTCHA v2 Configuration (for API Key Protection)</span>
                    <form action="/admin/save_recaptcha_config" method="POST" class="grid grid-cols-1 sm:grid-cols-3 gap-3">
                        <input type="text" name="site_key" value="{{ ad_config.get('recaptcha_site_key','') }}" placeholder="reCAPTCHA Site Key (6Lc...)" class="bg-gray-900 border border-gray-700 rounded px-3 py-2 text-xs text-white focus:outline-none focus:border-cyan-500 font-mono">
                        <input type="text" name="secret_key" value="{{ ad_config.get('recaptcha_secret_key','') }}" placeholder="reCAPTCHA Secret Key" class="bg-gray-900 border border-gray-700 rounded px-3 py-2 text-xs text-white focus:outline-none focus:border-cyan-500 font-mono">
                        <button type="submit" class="bg-cyan-700 hover:bg-cyan-600 text-xs font-bold uppercase py-2 rounded transition">Save reCAPTCHA Keys</button>
                    </form>
                    <p class="text-[10px] text-gray-500 mt-2">Get keys at <a href="https://www.google.com/recaptcha/admin" target="_blank" class="text-cyan-400 hover:underline">google.com/recaptcha/admin</a>. If no keys set, reCAPTCHA is in dev bypass mode.</p>
                </div>
            </div>
            {% endif %}
        </div>
 
        {% else %}
        <!-- USER VIEW -->
        <div class="px-6 py-4 border-b border-gray-700">
            <h3 class="font-semibold text-lg text-gray-200">Global Virtual Environment Deployments</h3>
        </div>
        <div class="overflow-x-auto">
            <table class="w-full text-left border-collapse">
                <thead>
                    <tr class="bg-gray-900 text-gray-400 text-xs uppercase tracking-wider font-semibold border-b border-gray-700">
                        <th class="px-6 py-3">Server Identity</th>
                        <th class="px-6 py-3">Type</th>
                        <th class="px-6 py-3">Access Link</th>
                        <th class="px-6 py-3">Status</th>
                        <th class="px-6 py-3 text-right">Directives</th>
                    </tr>
                </thead>
                <tbody class="divide-y divide-gray-700 text-sm font-mono">
                    {% if not servers %}
                    <tr><td colspan="5" class="px-6 py-12 text-center text-gray-500">No virtual environments provisioned yet.</td></tr>
                    {% endif %}
                    {% for server in servers %}
                    <tr class="hover:bg-gray-750 transition">
                        <td class="px-6 py-4 text-gray-300 font-bold text-xs">{{ server.name }}</td>
                        <td class="px-6 py-4">
                            {% if server.type == 'secure_tunnel' %}
                                <span class="bg-emerald-900/40 text-emerald-300 border border-emerald-700 px-2.5 py-0.5 rounded-md text-xs font-bold">🔒 GHOST TUNNEL</span>
                            {% else %}
                                <span class="bg-blue-900/50 text-blue-300 border border-blue-700 px-2.5 py-0.5 rounded-md text-xs font-bold">🌐 WEB HOST</span>
                            {% endif %}
                        </td>
                        <td class="px-6 py-4 text-xs">
                            {% if server.status == 'Live' %}
                                {% if server.type == 'website' %}
                                    <a href="{{ current_root }}/site/{{ server.name }}" target="_blank" class="text-cyan-400 hover:underline font-bold">{{ current_root }}/site/{{ server.name }} ↗</a>
                                {% else %}
                                    <a href="{{ current_root }}/launch_tunnel/{{ server.name }}" target="_blank" class="bg-emerald-600 hover:bg-emerald-500 text-white font-bold px-3 py-1 rounded-md text-[11px] transition uppercase inline-block">Launch Ghost ↗</a>
                                {% endif %}
                            {% else %}
                                <span class="text-gray-500 italic">Suspended</span>
                            {% endif %}
                        </td>
                        <td class="px-6 py-4">
                            {% if server.status == 'Live' %}
                            <span class="inline-flex items-center px-2 py-0.5 rounded text-xs font-medium bg-emerald-900 text-emerald-300 border border-emerald-700 animate-pulse">● Running</span>
                            {% else %}
                            <span class="inline-flex items-center px-2 py-0.5 rounded text-xs font-medium bg-rose-900 text-rose-300 border border-rose-700">■ Suspended</span>
                            {% endif %}
                        </td>
                        <td class="px-6 py-4 text-right space-x-2">
                            <a href="/toggle/{{ server.id }}" class="bg-gray-700 hover:bg-gray-600 border border-gray-600 text-white text-xs px-2.5 py-1 rounded-md">Toggle</a>
                            <a href="/destroy/{{ server.id }}" class="bg-rose-700/80 hover:bg-rose-600 border border-rose-700 text-white text-xs px-2.5 py-1 rounded-md">Destroy</a>
                        </td>
                    </tr>
                    {% endfor %}
                </tbody>
            </table>
        </div>
        {% endif %}
    </div>
</div>
 
<!-- SETTINGS PANEL -->
<div id="vj-settings-panel" class="vj-board-section hidden bg-gray-800 p-6 rounded-xl border border-cyan-500/30 shadow-xl space-y-4">
    <div class="border-b border-gray-700 pb-2">
        <h3 class="text-cyan-400 text-sm font-bold uppercase tracking-wider flex items-center gap-2">🔧 Cluster System Settings</h3>
        <p class="text-xs text-gray-400 mt-1">Advanced framework mechanics and system partitions.</p>
    </div>
    <div class="grid grid-cols-1 md:grid-cols-2 gap-4 font-mono text-xs">
        {% for set in custom_settings %}
        <div class="bg-gray-900 p-4 rounded-xl border border-gray-700/60">
            <span class="text-gray-400 font-bold block mb-2">{{ set.key }}</span>
            <div class="p-2.5 bg-gray-950 rounded border border-gray-800 text-cyan-400 break-all">{{ set.value }}</div>
        </div>
        {% endfor %}
 
        <!-- API Key Reveal -->
        <div class="bg-gray-900 p-4 rounded-xl border border-cyan-700/40 md:col-span-2">
            <span class="text-cyan-300 font-bold block mb-1">🔑 Your API Key</span>
            <p class="text-gray-500 text-[10px] mb-3">Complete reCAPTCHA verification to reveal your API key. Keep it private — it grants full account access.</p>
            <div id="apikey-masked" class="flex items-center gap-3 flex-wrap">
                <div class="flex-1 p-2.5 bg-gray-950 rounded border border-gray-800 text-gray-600 font-mono text-sm tracking-widest select-none">●●●●●●●●●●●●●●●●</div>
                <button onclick="vjShowRecaptchaForKey()" class="bg-cyan-600 hover:bg-cyan-500 text-xs font-bold uppercase px-4 py-2 rounded transition">Reveal with reCAPTCHA</button>
            </div>
            <div id="apikey-recaptcha-block" class="hidden mt-3 space-y-3">
                {% if rcaptcha_site_key %}
                <div class="g-recaptcha" data-sitekey="{{ rcaptcha_site_key }}" data-callback="vjOnRecaptchaDone" id="rcaptcha-widget-key"></div>
                {% else %}
                <div class="bg-gray-800 border border-gray-700 rounded p-4 text-xs">
                    <p class="text-amber-400 font-bold mb-2">⚠️ reCAPTCHA not configured yet.</p>
                    <p class="text-gray-400 mb-3">Admin must set reCAPTCHA keys in the admin panel. Dev bypass: click below.</p>
                    <button onclick="vjOnRecaptchaDone('dev_bypass')" class="bg-amber-600 hover:bg-amber-500 text-xs font-bold px-4 py-2 rounded uppercase">Dev Bypass (No reCAPTCHA)</button>
                </div>
                {% endif %}
            </div>
            <div id="apikey-revealed" class="hidden mt-3 p-3 bg-gray-950 rounded border border-emerald-700/40">
                <div class="text-[10px] text-emerald-400 font-bold mb-1">✅ API KEY VERIFIED — DO NOT SHARE</div>
                <div id="apikey-value" class="font-mono text-emerald-300 text-sm select-all break-all"></div>
                <div class="flex gap-2 mt-2 flex-wrap">
                    <button onclick="vjCopyApiKey()" class="bg-gray-700 hover:bg-gray-600 text-xs px-3 py-1 rounded font-mono">📋 Copy</button>
                    <button onclick="vjRegenApiKey()" class="bg-rose-800 hover:bg-rose-700 text-xs px-3 py-1 rounded font-mono">🔄 Regenerate Key</button>
                </div>
            </div>
        </div>
    </div>
</div>
 
<!-- API KEY & LOGS PANEL -->
<div id="vj-apikey-panel" class="vj-board-section hidden bg-gray-800 p-6 rounded-xl border border-cyan-500/30 shadow-xl space-y-4">
    <div class="border-b border-gray-700 pb-2">
        <h3 class="text-cyan-400 text-sm font-bold uppercase tracking-wider flex items-center gap-2">🔑 API Key Management &amp; Usage Logs</h3>
    </div>
 
    <div class="bg-gray-900 p-4 rounded-xl border border-cyan-700/30">
        <div id="apilog-masked" class="flex items-center gap-3 flex-wrap">
            <div class="flex-1 p-2.5 bg-gray-950 rounded border border-gray-800 text-gray-600 font-mono text-sm tracking-widest select-none">●●●●●●●●●●●●●●●●</div>
            <button onclick="vjShowRecaptchaForKeyLog()" class="bg-cyan-600 hover:bg-cyan-500 text-xs font-bold uppercase px-4 py-2 rounded transition">Verify reCAPTCHA to View Key</button>
        </div>
        <div id="apilog-recaptcha-block" class="hidden mt-3 space-y-3">
            {% if rcaptcha_site_key %}
            <div class="g-recaptcha" data-sitekey="{{ rcaptcha_site_key }}" data-callback="vjOnLogRecaptchaDone" id="rcaptcha-widget-log"></div>
            {% else %}
            <div class="bg-gray-800 border border-gray-700 rounded p-3 text-xs">
                <p class="text-amber-400 font-bold mb-2">⚠️ No reCAPTCHA configured — Dev mode active.</p>
                <button onclick="vjOnLogRecaptchaDone('dev_bypass')" class="bg-amber-600 hover:bg-amber-500 text-xs font-bold px-4 py-2 rounded uppercase">Dev Bypass</button>
            </div>
            {% endif %}
        </div>
        <div id="apilog-revealed" class="hidden mt-3 space-y-3">
            <div class="p-3 bg-gray-950 rounded border border-emerald-700/40">
                <div class="text-[10px] text-emerald-400 font-bold mb-1">✅ YOUR API KEY</div>
                <div id="apilog-key-value" class="font-mono text-emerald-300 text-sm select-all break-all"></div>
                <div class="flex gap-2 mt-2 flex-wrap">
                    <button onclick="vjCopyApiKeyLog()" class="bg-gray-700 hover:bg-gray-600 text-xs px-3 py-1 rounded font-mono">📋 Copy</button>
                    <button onclick="vjRegenApiKeyLog()" class="bg-rose-800 hover:bg-rose-700 text-xs px-3 py-1 rounded font-mono">🔄 Regenerate</button>
                </div>
            </div>
 
            <div>
                <h4 class="text-xs font-bold text-gray-400 uppercase tracking-wider mb-2">📜 API Key Usage Logs</h4>
                <div id="apilog-entries" class="space-y-1 max-h-[300px] overflow-y-auto">
                    <p class="text-xs text-gray-500 italic font-mono">Loading logs...</p>
                </div>
            </div>
        </div>
    </div>
</div>
 
{% for ctrl in system_controls %}
<div id="ctrl-{{ ctrl.id }}" class="vj-board-section hidden bg-gray-800 p-6 rounded-xl border border-cyan-500/30 shadow-xl space-y-4">
    <div class="border-b border-gray-700 pb-2">
        <h3 class="text-cyan-400 text-sm font-bold uppercase tracking-wider">⚙️ {{ ctrl.name }}</h3>
    </div>
    <div class="bg-gray-900 p-4 rounded-xl border border-gray-700/60 font-mono text-xs text-gray-300">
        {{ ctrl.content | safe }}
    </div>
</div>
{% endfor %}
 
<script>
function toggleFileInput(val) {
    var fb = document.getElementById('file-upload-block');
    var ub = document.getElementById('target-url-block');
    var fi = fb.querySelector('input[type="file"]');
    if (val === 'secure_tunnel') {
        fb.classList.add('hidden'); ub.classList.remove('hidden');
        fi.removeAttribute('required');
    } else {
        fb.classList.remove('hidden'); ub.classList.add('hidden');
        fi.setAttribute('required','required');
    }
}
 
function launchInstantGhost() {
    var urlInput = document.getElementById('instant-ghost-url').value.trim();
    if (!urlInput) { return alert("Please provide a target URL first."); }
    if (!urlInput.startsWith('http://') && !urlInput.startsWith('https://')) { urlInput = 'https://' + urlInput; }
    var tempNodeName = 'inst-' + Math.random().toString(36).substring(2,8);
    document.getElementById('ghost-status-badge').innerText = 'LAUNCHING...';
    document.getElementById('ghost-status-badge').className = 'text-amber-400';
    fetch('/register_instant_proxy', {
        method: 'POST',
        headers: {'Content-Type':'application/json'},
        body: JSON.stringify({name: tempNodeName, url: urlInput})
    }).then(function(r){ return r.json(); }).then(function(data) {
        if (data.status === "Registered") {
            document.getElementById('ghost-status-badge').innerText = 'SESSION ACTIVE';
            document.getElementById('ghost-status-badge').className = 'text-emerald-400';
            var root = window.location.origin;
            window.open(root + '/launch_tunnel/' + tempNodeName, '_blank');
        } else {
            document.getElementById('ghost-status-badge').innerText = 'ERROR: ' + (data.error||'Unknown');
            document.getElementById('ghost-status-badge').className = 'text-rose-400';
        }
    }).catch(function(e){
        document.getElementById('ghost-status-badge').innerText = 'NETWORK ERROR';
        document.getElementById('ghost-status-badge').className = 'text-rose-400';
    });
}
 
// ── API KEY reveal (settings panel)
function vjShowRecaptchaForKey() {
    document.getElementById('apikey-recaptcha-block').classList.remove('hidden');
}
function vjOnRecaptchaDone(token) {
    fetch('/api/reveal_api_key', {
        method: 'POST',
        headers: {'Content-Type':'application/json'},
        body: JSON.stringify({token: token})
    }).then(function(r){ return r.json(); }).then(function(d){
        if (d.api_key) {
            document.getElementById('apikey-value').innerText = d.api_key;
            document.getElementById('apikey-recaptcha-block').classList.add('hidden');
            document.getElementById('apikey-masked').classList.add('hidden');
            document.getElementById('apikey-revealed').classList.remove('hidden');
        } else {
            alert('reCAPTCHA failed or error: ' + (d.error || 'Unknown'));
        }
    });
}
function vjCopyApiKey() {
    var val = document.getElementById('apikey-value').innerText;
    navigator.clipboard.writeText(val).then(function(){ alert('API Key copied!'); });
}
function vjRegenApiKey() {
    if (!confirm('Regenerate your API key? Old key will stop working.')) return;
    fetch('/api/regenerate_api_key', {method:'POST'}).then(function(r){ return r.json(); }).then(function(d){
        if (d.api_key) { document.getElementById('apikey-value').innerText = d.api_key; alert('New API key generated!'); }
    });
}
 
// ── API KEY LOGS panel
function vjShowRecaptchaForKeyLog() {
    document.getElementById('apilog-recaptcha-block').classList.remove('hidden');
}
function vjOnLogRecaptchaDone(token) {
    fetch('/api/reveal_api_key', {
        method: 'POST',
        headers: {'Content-Type':'application/json'},
        body: JSON.stringify({token: token})
    }).then(function(r){ return r.json(); }).then(function(d){
        if (d.api_key) {
            document.getElementById('apilog-key-value').innerText = d.api_key;
            document.getElementById('apilog-recaptcha-block').classList.add('hidden');
            document.getElementById('apilog-masked').classList.add('hidden');
            document.getElementById('apilog-revealed').classList.remove('hidden');
            // Load logs
            fetch('/api/get_key_logs').then(function(r){ return r.json(); }).then(function(logs){
                var el = document.getElementById('apilog-entries');
                if (!logs.length) { el.innerHTML = '<p class="text-xs text-gray-500 italic font-mono">No usage logs yet.</p>'; return; }
                el.innerHTML = logs.map(function(l){ return '<div class="p-2 bg-gray-950 rounded border border-gray-800 text-xs font-mono text-gray-400">'+l+'</div>'; }).join('');
            });
        } else {
            alert('reCAPTCHA failed: ' + (d.error || 'Unknown'));
        }
    });
}
function vjCopyApiKeyLog() {
    navigator.clipboard.writeText(document.getElementById('apilog-key-value').innerText).then(function(){ alert('Copied!'); });
}
function vjRegenApiKeyLog() {
    if (!confirm('Regenerate API key? Old key will stop working immediately.')) return;
    fetch('/api/regenerate_api_key', {method:'POST'}).then(function(r){ return r.json(); }).then(function(d){
        if (d.api_key) { document.getElementById('apilog-key-value').innerText = d.api_key; alert('New key generated!'); }
    });
}
</script>
"""
 
# ─────────────────────────────────────────────────────────
#  TUNNEL VIEWER TEMPLATE  (with improved error handling)
# ─────────────────────────────────────────────────────────
TUNNEL_VIEWER_TEMPLATE = """
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>System Task</title>
    <script src="https://cdn.tailwindcss.com"></script>
    <script src="https://cdnjs.cloudflare.com/ajax/libs/crypto-js/4.1.1/crypto-js.min.js"></script>
    <style>
        body, html { margin: 0; padding: 0; width: 100%; height: 100%; overflow: hidden; background: #07070e; color: #e2e8f0; font-family: monospace; }
        #vj-panic-shield { position:fixed; inset:0; background:#030307; z-index:999999999; display:none; justify-content:center; align-items:center; color:#ef4444; font-size:14px; letter-spacing:4px; font-weight:bold; }
        #vj-frame-loader { position:absolute; inset:0; background:#07070e; z-index:40; display:flex; flex-direction:column; justify-content:center; align-items:center; }
        .vj-spinner { width:40px; height:40px; border:3px solid rgba(6,182,212,0.1); border-top-color:#06b6d4; border-radius:50%; animation:spin 0.8s linear infinite; }
        @keyframes spin { to { transform:rotate(360deg); } }
    </style>
</head>
<body class="flex flex-col h-screen select-none">
    <div id="vj-panic-shield">⚠️ SECURITY OVERRIDE ACTIVE // PURGING CACHE RAM...</div>
    {{ cinematic_intro | safe }}
    <header class="bg-[#0f0f1a] border-b border-gray-800 p-3 flex flex-wrap items-center justify-between gap-3 shadow-lg z-50">
        <div class="flex items-center gap-3">
            <span class="flex h-2.5 w-2.5 relative">
              <span class="animate-ping absolute inline-flex h-full w-full rounded-full bg-emerald-400 opacity-75"></span>
              <span class="relative inline-flex rounded-full h-2.5 w-2.5 bg-emerald-500"></span>
            </span>
            <div class="text-cyan-400 font-black text-xs tracking-widest">ENCRYPTED_CORE//VAULT</div>
            <div id="net-badge" class="text-[10px] px-2 py-0.5 rounded font-bold border border-gray-700 bg-gray-900 text-gray-400">DIAGNOSING INTERNET TYPE...</div>
        </div>
        <div class="flex items-center gap-2 flex-wrap">
            <input id="tunnel-new-url" type="text" placeholder="Navigate to new URL..." class="bg-gray-900 border border-gray-700 rounded px-3 py-1.5 text-xs text-white font-mono focus:outline-none focus:border-cyan-500 w-48">
            <button onclick="navigateTunnelTo()" class="bg-cyan-700 hover:bg-cyan-600 text-xs font-bold px-3 py-1.5 rounded uppercase tracking-wide">Go</button>
            <div class="text-[10px] text-gray-400"> Panic: <span class="bg-rose-950 border border-rose-800 px-1.5 py-0.5 rounded text-rose-300 font-bold font-mono">1 + L</span></div>
            <button onclick="executePanicWipePurge()" class="bg-rose-900 hover:bg-rose-800 border border-rose-700 text-white text-[10px] font-bold px-3 py-1.5 rounded uppercase">Instant Close</button>
        </div>
    </header>
    <div class="flex-1 w-full bg-[#07070e] relative">
        <div id="vj-frame-loader">
            <div class="vj-spinner mb-4"></div>
            <div id="loader-speed-status" class="text-xs text-gray-400 uppercase tracking-widest">Securing content chunks...</div>
        </div>
        <div id="vj-error-overlay" class="hidden absolute inset-0 flex flex-col justify-center items-center z-30 bg-[#07070e]">
            <div class="text-center max-w-md px-6">
                <div class="text-4xl mb-4">🔒</div>
                <h2 class="text-rose-400 font-bold text-lg mb-2">Target Site Blocked</h2>
                <p class="text-gray-400 text-sm mb-4" id="error-detail-msg">The website blocked proxy rendering. Try a different site or a direct URL.</p>
                <button onclick="retryWithDirectMode()" class="bg-cyan-700 hover:bg-cyan-600 text-xs font-bold px-5 py-2 rounded uppercase tracking-wider">Retry</button>
            </div>
        </div>
        <iframe id="vj-secure-frame" class="w-full h-full border-none bg-transparent opacity-0 transition-opacity duration-300" sandbox="allow-scripts allow-same-origin allow-forms allow-popups"></iframe>
    </div>
    <script>
        const serverIdentity = "{{ server_name }}";
        const dynamicHexSeed = "{{ aes_seed_hex }}";
        let keysPressed = {};
        window.addEventListener('keydown', function(e){ keysPressed[e.key.toLowerCase()]=true; if(keysPressed['1']&&keysPressed['l']) executePanicWipePurge(); });
        window.addEventListener('keyup', function(e){ delete keysPressed[e.key.toLowerCase()]; });
 
        function detectNetworkProfile(rtt) {
            var badge = document.getElementById('net-badge');
            if (rtt < 180) { badge.innerText="INTERNET: HIGH SPEED (4G/5G/FIBER)"; badge.className="text-[10px] px-2 py-0.5 rounded font-bold border border-emerald-700 bg-emerald-950/40 text-emerald-400"; }
            else if (rtt < 450) { badge.innerText="INTERNET: MEDIUM SPEED (3G/NORMAL)"; badge.className="text-[10px] px-2 py-0.5 rounded font-bold border border-amber-700 bg-amber-950/40 text-amber-400"; }
            else { badge.innerText="INTERNET: LOW BANDWIDTH (SLOW/STALLED)"; badge.className="text-[10px] px-2 py-0.5 rounded font-bold border border-rose-700 bg-rose-950/40 text-rose-400"; }
        }
 
        function loadCryptoIsolatedFrame() {
            document.getElementById('vj-frame-loader').style.display='flex';
            document.getElementById('vj-error-overlay').classList.add('hidden');
            var startTime = performance.now();
            fetch('/tunnel/crypto_stream/' + encodeURIComponent(serverIdentity))
            .then(function(res){ detectNetworkProfile(performance.now()-startTime); return res.json(); })
            .then(function(payload){
                if (payload.error) {
                    document.getElementById('error-detail-msg').innerText = payload.error;
                    document.getElementById('vj-frame-loader').style.display='none';
                    document.getElementById('vj-error-overlay').classList.remove('hidden');
                    return;
                }
                try {
                    var key = CryptoJS.enc.Hex.parse(dynamicHexSeed);
                    var decrypted = CryptoJS.AES.decrypt(payload.cipher, key, {iv: key, mode: CryptoJS.mode.CBC, padding: CryptoJS.pad.Pkcs7});
                    var cleanHtml = decrypted.toString(CryptoJS.enc.Utf8);
                    if (!cleanHtml || cleanHtml.length < 10) {
                        document.getElementById('error-detail-msg').innerText = 'Decryption returned empty — target may block proxy access.';
                        document.getElementById('vj-frame-loader').style.display='none';
                        document.getElementById('vj-error-overlay').classList.remove('hidden');
                        return;
                    }
                    var frame = document.getElementById('vj-secure-frame');
                    frame.srcdoc = cleanHtml;
                    frame.onload = function(){ document.getElementById('vj-frame-loader').style.display='none'; frame.classList.remove('opacity-0'); };
                    setTimeout(function(){
                        if (document.getElementById('vj-frame-loader').style.display!=='none') {
                            document.getElementById('vj-frame-loader').style.display='none';
                            frame.classList.remove('opacity-0');
                        }
                    }, 8000);
                } catch(err) {
                    document.getElementById('error-detail-msg').innerText = 'Decryption error: ' + err.message;
                    document.getElementById('vj-frame-loader').style.display='none';
                    document.getElementById('vj-error-overlay').classList.remove('hidden');
                }
            }).catch(function(e){
                document.getElementById('error-detail-msg').innerText = 'Network error: ' + e.message;
                document.getElementById('vj-frame-loader').style.display='none';
                document.getElementById('vj-error-overlay').classList.remove('hidden');
            });
        }
 
        function navigateTunnelTo() {
            var newUrl = document.getElementById('tunnel-new-url').value.trim();
            if (!newUrl) return;
            if (!newUrl.startsWith('http')) newUrl = 'https://' + newUrl;
            fetch('/tunnel/update_target/' + encodeURIComponent(serverIdentity), {
                method:'POST', headers:{'Content-Type':'application/json'},
                body: JSON.stringify({url: newUrl})
            }).then(function(){ loadCryptoIsolatedFrame(); });
        }
 
        function retryWithDirectMode() { loadCryptoIsolatedFrame(); }
 
        function executePanicWipePurge() {
            document.getElementById('vj-panic-shield').style.display='flex';
            var frame = document.getElementById('vj-secure-frame');
            if (frame) frame.remove();
            fetch('/destroy_ghost_session/' + encodeURIComponent(serverIdentity), {method:'POST'})
            .then(function(){ window.close(); }).catch(function(){ window.location.replace('https://www.google.com'); });
        }
        window.onload = loadCryptoIsolatedFrame;
    </script>
</body>
</html>
"""
 
# ─────────────────────────────────────────────────────────
#  LOGIN CONTENT (with API key tab)
# ─────────────────────────────────────────────────────────
LOGIN_CONTENT = """
<div class="max-w-md mx-auto mt-16 bg-gray-800 p-8 rounded-xl shadow-2xl border border-gray-700">
    <h2 class="text-xl font-bold mb-2 text-center text-cyan-300 tracking-wide">Terminal Authorization</h2>
    <p class="text-center text-xs text-gray-400 mb-5">Authenticate with credentials or your API key.</p>
 
    {% if error_msg %}
    <div class="bg-rose-900/40 border border-rose-700 rounded-lg p-3 mb-4 text-xs text-rose-300 text-center">{{ error_msg }}</div>
    {% endif %}
 
    <!-- Tabs -->
    <div class="flex rounded-lg overflow-hidden border border-gray-700 mb-5">
        <button onclick="vjLoginTab('email')" id="tab-email" class="flex-1 py-2 text-xs font-bold uppercase tracking-wider transition bg-cyan-700 text-white">Email &amp; Password</button>
        <button onclick="vjLoginTab('apikey')" id="tab-apikey" class="flex-1 py-2 text-xs font-bold uppercase tracking-wider transition bg-gray-900 text-gray-400 hover:text-white">🔑 API Key Login</button>
    </div>
 
    <!-- Email + Password Tab -->
    <div id="login-tab-email">
        <form method="POST" action="/login" class="space-y-4">
            <div>
                <label class="block text-xs font-semibold uppercase tracking-wider text-gray-400 mb-1">Identity Terminal Email</label>
                <input type="email" name="email" required placeholder="admin@outlook.vj" class="w-full bg-gray-900 border border-gray-600 rounded-lg p-2.5 text-white font-mono focus:outline-none focus:border-cyan-500">
            </div>
            <div>
                <label class="block text-xs font-semibold uppercase tracking-wider text-gray-400 mb-1">Access Passkey</label>
                <input type="password" name="password" required placeholder="••••••••" class="w-full bg-gray-900 border border-gray-600 rounded-lg p-2.5 text-white focus:outline-none focus:border-cyan-500">
            </div>
            <button type="submit" class="w-full bg-cyan-600 hover:bg-cyan-500 text-white font-bold py-2.5 rounded-lg transition shadow-lg tracking-wider uppercase text-xs">Authorize Token</button>
        </form>
    </div>
 
    <!-- API Key Tab -->
    <div id="login-tab-apikey" class="hidden">
        <form method="POST" action="/login_with_key" class="space-y-4">
            <div>
                <label class="block text-xs font-semibold uppercase tracking-wider text-gray-400 mb-1">Your API Key</label>
                <input type="text" name="api_key" required placeholder="Paste your API key here..." class="w-full bg-gray-900 border border-gray-600 rounded-lg p-2.5 text-white font-mono focus:outline-none focus:border-emerald-500 text-sm tracking-wider">
                <p class="text-[10px] text-gray-500 mt-1">The 16-character hex key assigned to your account.</p>
            </div>
            <button type="submit" class="w-full bg-emerald-600 hover:bg-emerald-500 text-white font-bold py-2.5 rounded-lg transition shadow-lg tracking-wider uppercase text-xs">Login with API Key</button>
        </form>
    </div>
 
    <div class="mt-6 pt-4 border-t border-gray-700 text-center">
        <p class="text-xs text-gray-400">Need an account? <a href="/view_register" class="text-cyan-400 hover:underline font-bold">Register New Account</a></p>
    </div>
</div>
<script>
function vjLoginTab(tab) {
    document.getElementById('login-tab-email').classList.toggle('hidden', tab !== 'email');
    document.getElementById('login-tab-apikey').classList.toggle('hidden', tab !== 'apikey');
    document.getElementById('tab-email').className = 'flex-1 py-2 text-xs font-bold uppercase tracking-wider transition ' + (tab==='email' ? 'bg-cyan-700 text-white' : 'bg-gray-900 text-gray-400 hover:text-white');
    document.getElementById('tab-apikey').className = 'flex-1 py-2 text-xs font-bold uppercase tracking-wider transition ' + (tab==='apikey' ? 'bg-emerald-700 text-white' : 'bg-gray-900 text-gray-400 hover:text-white');
}
</script>
"""
 
# ─────────────────────────────────────────────────────────
#  REGISTER CONTENT  (unchanged)
# ─────────────────────────────────────────────────────────
REGISTER_CONTENT = """
<div class="max-w-md mx-auto mt-16 bg-gray-800 p-8 rounded-xl shadow-2xl border border-gray-700">
    <h2 class="text-xl font-bold mb-2 text-center text-emerald-300 tracking-wide">Create Environment Partition</h2>
    <p class="text-center text-xs text-gray-400 mb-6">Register a brand new user identification code.</p>
 
    {% if error_msg %}
    <div class="bg-rose-900/40 border border-rose-700 rounded-lg p-3 mb-4 text-xs text-rose-300 text-center">{{ error_msg }}</div>
    {% endif %}
 
    <form method="POST" action="/register" class="space-y-4">
        <div>
            <label class="block text-xs font-semibold uppercase tracking-wider text-gray-400 mb-1">New Terminal Email</label>
            <input type="email" name="email" required placeholder="user@outlook.vj" class="w-full bg-gray-900 border border-gray-600 rounded-lg p-2.5 text-white font-mono focus:outline-none focus:border-emerald-500">
        </div>
        <div>
            <label class="block text-xs font-semibold uppercase tracking-wider text-gray-400 mb-1">New Access Passkey</label>
            <input type="password" name="password" required placeholder="••••••••" class="w-full bg-gray-900 border border-gray-600 rounded-lg p-2.5 text-white focus:outline-none focus:border-emerald-500">
        </div>
        <button type="submit" class="w-full bg-emerald-600 hover:bg-emerald-500 text-white font-bold py-2.5 rounded-lg transition shadow-lg tracking-wider uppercase text-xs">Create Partition</button>
    </form>
 
    <div class="mt-6 pt-4 border-t border-gray-700 text-center">
        <p class="text-xs text-gray-400">Already have a token? <a href="/" class="text-cyan-400 hover:underline font-bold">Return to Login</a></p>
    </div>
</div>
"""
 
# ─────────────────────────────────────────────────────────
#  SERVER FULL PAGE
# ─────────────────────────────────────────────────────────
SERVER_FULL_PAGE = """
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Server Full</title>
    <script src="https://cdn.tailwindcss.com"></script>
</head>
<body class="bg-gray-900 text-gray-100 flex items-center justify-center min-h-screen">
    <div class="text-center max-w-md px-6">
        <div class="text-6xl mb-6">⚠️</div>
        <h1 class="text-2xl font-black text-amber-400 tracking-widest mb-3 uppercase">Server Is Full</h1>
        <p class="text-gray-400 text-sm mb-2">Maximum concurrent users (300) reached.</p>
        <p class="text-gray-500 text-xs mb-6 font-mono">Total registered users: {{ total_users }}+ — Please come back later.</p>
        <div class="text-xs text-gray-600 font-mono">This page will auto-refresh in <span id="countdown">60</span>s</div>
    </div>
    <script>
        var c = 60;
        setInterval(function(){ c--; document.getElementById('countdown').innerText=c; if(c<=0) location.reload(); }, 1000);
    </script>
</body>
</html>
"""
 
# ═══════════════════════════════════════════════════════════
#  ROUTES – Proxy & Tunnel
# ═══════════════════════════════════════════════════════════
 
@app.route('/register_instant_proxy', methods=['POST'])
def register_instant_proxy():
    if 'user' not in session: return jsonify({"error": "Unauthorized"}), 401
    payload = request.get_json(silent=True)
    if not payload or 'name' not in payload or 'url' not in payload:
        return jsonify({"error": "Invalid format"}), 400
    server_name = payload['name'].strip().lower()
    target_url  = payload['url'].strip()
    if not target_url.startswith(("http://","https://")):
        target_url = "https://" + target_url
    server_id  = f"srv-{uuid.uuid4().hex[:6]}"
    new_server = {"id": server_id, "owner": session['user'], "name": server_name,
                  "type": "secure_tunnel", "status": "Live", "target_url": target_url}
    DATA_STORE["active_servers"].append(new_server)
    save_data_store()
    return jsonify({"status": "Registered", "code": 200})
 
@app.route('/tunnel/update_target/<project_name>', methods=['POST'])
def update_tunnel_target(project_name):
    if 'user' not in session: return jsonify({"error": "Unauthorized"}), 401
    payload = request.get_json(silent=True)
    new_url = payload.get("url", "").strip() if payload else ""
    if not new_url: return jsonify({"error": "No URL"}), 400
    clean = project_name.strip().lower()
    for s in DATA_STORE["active_servers"]:
        if s["name"] == clean and s["type"] == "secure_tunnel":
            s["target_url"] = new_url
            break
    save_data_store()
    return jsonify({"status": "Updated"})
 
@app.route('/launch_tunnel/<project_name>')
def view_secure_tunnel(project_name):
    target_server = None
    clean_name = project_name.strip().lower()
    for s in DATA_STORE["active_servers"]:
        if s["name"] == clean_name and s["type"] == "secure_tunnel":
            target_server = s; break
    if not target_server or target_server["status"] != "Live":
        return "<h1 style='font-family:monospace;color:#ef4444;padding:40px;'>Session Expired or Revoked.</h1>", 404
    key_hex = VOLATILE_AES_KEY.hex()
    response_content = render_template_string(TUNNEL_VIEWER_TEMPLATE,
        cinematic_intro=CINEMATIC_OVERLAY, server_name=clean_name, aes_seed_hex=key_hex)
    resp = Response(response_content, headers=ANTI_FORENSIC_HEADERS)
    resp.headers.pop('X-Frame-Options', None)
    return resp
 
@app.route('/tunnel/crypto_stream/<project_name>')
def stream_crypto_isolated_payload(project_name):
    target_server = None
    clean_name = project_name.strip().lower()
    for s in DATA_STORE["active_servers"]:
        if s["name"] == clean_name and s["type"] == "secure_tunnel":
            target_server = s; break
    if not target_server or target_server["status"] != "Live":
        return jsonify({"error": "Session Not Found or Terminated"}), 403
    target_url_str = (target_server.get("target_url") or "").strip()
    if not target_url_str:
        return jsonify({"error": "No target URL set for this tunnel"}), 400
    if not target_url_str.startswith(("http://","https://")):
        target_url_str = "https://" + target_url_str
    try:
        parsed_url = urlparse(target_url_str)
        hostname = (parsed_url.hostname or "").lower()
        if hostname in ["localhost","127.0.0.1","0.0.0.0"] or hostname.startswith("192.168."):
            return jsonify({"error": "SSRF Target Restricted"}), 403
    except Exception:
        return jsonify({"error": "Invalid Target URL"}), 400
    try:
        hdrs = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.5",
            "Referer": "https://www.google.com/"
        }
        res = requests.get(target_url_str, headers=hdrs, timeout=15, allow_redirects=True)
        html_text = res.text
        html_text = re.sub(r'<meta[^>]*http-equiv=["\']?Content-Security-Policy["\']?[^>]*>', '', html_text, flags=re.IGNORECASE)
        html_text = re.sub(r'<meta[^>]*http-equiv=["\']?X-Frame-Options["\']?[^>]*>', '', html_text, flags=re.IGNORECASE)
        dark_injection = f"""
        <base href="{target_url_str}">
        <style>
            html, body {{ background-color: #07070e !important; color: #cbd5e1 !important; }}
            p, span, h1, h2, h3, h4, li, a {{ color: #cbd5e1 !important; }}
        </style>
        """
        if "</head>" in html_text:
            html_text = html_text.replace("</head>", f"{dark_injection}\n</head>")
        else:
            html_text = dark_injection + html_text
        encrypted_blob = encrypt_payload(html_text, VOLATILE_AES_KEY)
        return Response(json.dumps({"cipher": encrypted_blob}), mimetype="application/json", headers=ANTI_FORENSIC_HEADERS)
    except requests.exceptions.Timeout:
        err = "<div style='color:#ef4444;font-family:sans-serif;text-align:center;padding:60px;'><h2>Connection Timed Out</h2><p>The target site took too long to respond.</p></div>"
        return jsonify({"cipher": encrypt_payload(err, VOLATILE_AES_KEY)})
    except Exception as e:
        err = f"<div style='color:#ef4444;font-family:sans-serif;text-align:center;padding:60px;'><h2>Connection Failed</h2><p>{str(e)}</p></div>"
        return jsonify({"cipher": encrypt_payload(err, VOLATILE_AES_KEY)})
 
@app.route('/destroy_ghost_session/<project_name>', methods=['POST'])
def emergency_server_wipe(project_name):
    clean_name = project_name.strip().lower()
    DATA_STORE["active_servers"] = [s for s in DATA_STORE["active_servers"]
        if not (s['name'] == clean_name and s['type'] == 'secure_tunnel')]
    save_data_store()
    return jsonify({"status": "Wiped", "code": 200})
 
# ═══════════════════════════════════════════════════════════
#  ROUTES – App Database
# ═══════════════════════════════════════════════════════════
 
@app.route('/app/<project_name>/db', methods=['GET','POST','PUT','DELETE'])
def app_database_router(project_name):
    target_server = None
    for s in DATA_STORE["active_servers"]:
        if s["name"] == project_name.strip().lower() and s["type"] == "app":
            target_server = s; break
    if not target_server: return jsonify({"error": "Instance Not Found"}), 404
    if target_server["status"] != "Live": return jsonify({"error": "Instance Suspended"}), 403
    db_path = os.path.join(APP_DB_FOLDER, f"{target_server['id']}.json")
    if not os.path.exists(db_path):
        with open(db_path, "w") as f: json.dump({}, f)
    with open(db_path, "r") as f: db = json.load(f)
    if request.method == 'GET': return jsonify(db), 200
    elif request.method in ['POST','PUT']:
        incoming = request.get_json(silent=True)
        if incoming is None: return jsonify({"error": "Invalid JSON"}), 400
        if request.method == 'POST':
            db[f"node-{uuid.uuid4().hex[:6]}"] = incoming
        else:
            db = incoming
        with open(db_path, "w") as f: json.dump(db, f, indent=4)
        return jsonify({"status": "Success", "data": db}), 200
    elif request.method == 'DELETE':
        with open(db_path, "w") as f: json.dump({}, f)
        return jsonify({"status": "Cleared"}), 200
 
# ═══════════════════════════════════════════════════════════
#  ROUTES – Static Site Serving
# ═══════════════════════════════════════════════════════════
 
@app.route('/site/<project_name>')
@app.route('/site/<project_name>/<path:subpath>')
def stream_project_globally(project_name, subpath=None):
    target_server = None
    for s in DATA_STORE["active_servers"]:
        if s["name"] == project_name.strip().lower() and s["type"] == "website":
            target_server = s; break
    if not target_server or target_server["status"] != "Live":
        return "<h1>Site Offline.</h1>", 404
    if "path" not in target_server or not os.path.exists(target_server["path"]):
        return "<h1>Error: Deploy path not found. Redeploy assets.</h1>", 404
    base_dir = os.path.abspath(target_server["path"])
    contents = os.listdir(base_dir)
    if len(contents) == 1 and os.path.isdir(os.path.join(base_dir, contents[0])):
        base_dir = os.path.abspath(os.path.join(base_dir, contents[0]))
    if not subpath or subpath == "index.html":
        filepath = os.path.join(base_dir, "index.html")
        is_index = True
        if not os.path.exists(filepath):
            available = [f for f in os.listdir(base_dir) if os.path.isfile(os.path.join(base_dir, f))]
            if available:
                py_scripts = [f for f in available if f.endswith('.py')]
                filepath = os.path.join(base_dir, py_scripts[0] if py_scripts else available[0])
                is_index = False
    else:
        requested = os.path.abspath(os.path.join(base_dir, subpath))
        if not requested.startswith(base_dir): return abort(403)
        filepath = requested
        is_index = subpath.endswith("index.html")
    if os.path.isdir(filepath):
        filepath = os.path.join(filepath, "index.html"); is_index = True
    if os.path.exists(filepath):
        mimetype, _ = mimetypes.guess_type(filepath)
        if filepath.endswith('.py'): mimetype = "text/plain"
        if not mimetype: mimetype = "application/octet-stream"
        with open(filepath, "rb") as f: file_content = f.read()
        if is_index:
            try:
                decoded = file_content.decode("utf-8", errors="ignore")
                if "<body>" in decoded: decoded = decoded.replace("<body>", f"<body>\n{CINEMATIC_OVERLAY}")
                else: decoded = f"{CINEMATIC_OVERLAY}\n{decoded}"
                return decoded.encode("utf-8"), 200, {'Content-Type': mimetype}
            except: pass
        return file_content, 200, {'Content-Type': mimetype}
    return "<h1>404 File Not Found</h1>", 404
 
# ═══════════════════════════════════════════════════════════
#  ROUTES – Shared Files
# ═══════════════════════════════════════════════════════════
 
@app.route('/view_shared_asset/<path:filename>')
def view_shared_asset(filename):
    if 'user' not in session: return abort(401)
    file_path = os.path.join(SHARED_FILES_FOLDER, filename)
    if not os.path.exists(file_path): return "<h1>404 Asset Not Found</h1>", 404
    with open(file_path, 'rb') as f: raw = f.read()
    if filename.lower().endswith(('.html','.htm')):
        try:
            decoded = raw.decode('utf-8', errors='ignore')
            if "<body>" in decoded: decoded = decoded.replace("<body>", f"<body>\n{CINEMATIC_OVERLAY}")
            else: decoded = f"{CINEMATIC_OVERLAY}\n{decoded}"
            return Response(decoded, mimetype='text/html')
        except: return Response(raw, mimetype='text/html')
    elif filename.lower().endswith('.py'):
        decoded_text = raw.decode('utf-8', errors='ignore')
        tpl = f"""<!DOCTYPE html><html><head><meta charset="UTF-8"><script src="https://cdn.tailwindcss.com"></script></head>
        <body class="bg-gray-950 text-emerald-400 font-mono p-5 text-xs">
        <div class="max-w-full bg-gray-900 border border-gray-800 rounded-lg p-4 shadow-2xl">
        <div class="border-b border-gray-800 pb-2 mb-3 flex justify-between items-center text-[10px] text-gray-500 font-sans">
        <span>📜 SOURCE: {filename}</span><span>{len(decoded_text)} chars</span></div>
        <pre class="overflow-x-auto whitespace-pre-wrap break-all leading-relaxed bg-gray-950 p-4 rounded border border-gray-900"><code>{decoded_text}</code></pre>
        </div></body></html>"""
        return render_template_string(tpl)
    else:
        try:
            decoded_text = raw.decode('utf-8', errors='ignore')
            tpl = f"""<!DOCTYPE html><html><head><script src="https://cdn.tailwindcss.com"></script></head>
            <body class="bg-gray-950 text-gray-300 font-mono p-4 text-xs">
            <pre class="overflow-x-auto whitespace-pre-wrap bg-gray-900 p-4 rounded border border-gray-800"><code>{decoded_text}</code></pre>
            </body></html>"""
            return render_template_string(tpl)
        except: return raw, 200, {'Content-Type': 'application/octet-stream'}
 
@app.route('/admin/upload_shared', methods=['POST'])
def admin_upload_shared():
    if 'user' not in session or not is_admin_user(session['user']): return abort(403)
    file = request.files.get('shared_file')
    if file and file.filename != '':
        file.save(os.path.join(SHARED_FILES_FOLDER, file.filename))
    return redirect(url_for('index'))
 
@app.route('/admin/delete_shared/<path:filename>')
def admin_delete_shared(filename):
    if 'user' not in session or not is_admin_user(session['user']): return abort(403)
    fp = os.path.join(SHARED_FILES_FOLDER, filename)
    if os.path.exists(fp):
        shutil.rmtree(fp) if os.path.isdir(fp) else os.remove(fp)
    return redirect(url_for('index'))
 
# ═══════════════════════════════════════════════════════════
#  ROUTES – Admin: System Controls
# ═══════════════════════════════════════════════════════════
 
@app.route('/admin/add_control', methods=['POST'])
def admin_add_control():
    if 'user' not in session or not is_admin_user(session['user']): return abort(403)
    name = request.form.get('name','').strip()
    content = request.form.get('content','').strip()
    if name and content:
        DATA_STORE["system_controls"].append({"id": f"ctrl-{uuid.uuid4().hex[:6]}", "name": name, "content": content})
        save_data_store()
    return redirect(url_for('index'))
 
@app.route('/admin/edit_control/<cid>', methods=['POST'])
def admin_edit_control(cid):
    if 'user' not in session or not is_admin_user(session['user']): return abort(403)
    name = request.form.get('name','').strip()
    content = request.form.get('content','').strip()
    for ctrl in DATA_STORE["system_controls"]:
        if ctrl["id"] == cid:
            ctrl["name"] = name; ctrl["content"] = content; break
    save_data_store()
    return redirect(url_for('index'))
 
@app.route('/admin/delete_control/<cid>')
def admin_delete_control(cid):
    if 'user' not in session or not is_admin_user(session['user']): return abort(403)
    DATA_STORE["system_controls"] = [c for c in DATA_STORE["system_controls"] if c["id"] != cid]
    save_data_store()
    return redirect(url_for('index'))
 
# ═══════════════════════════════════════════════════════════
#  ROUTES – Admin: Settings
# ═══════════════════════════════════════════════════════════
 
@app.route('/admin/add_setting', methods=['POST'])
def admin_add_setting():
    if 'user' not in session or not is_admin_user(session['user']): return abort(403)
    key = request.form.get('key','').strip()
    value = request.form.get('value','').strip()
    if key and value:
        DATA_STORE["custom_settings"].append({"id": f"set-{uuid.uuid4().hex[:6]}", "key": key, "value": value})
        save_data_store()
    return redirect(url_for('index'))
 
@app.route('/admin/edit_setting/<sid>', methods=['POST'])
def admin_edit_setting(sid):
    if 'user' not in session or not is_admin_user(session['user']): return abort(403)
    key = request.form.get('key','').strip()
    value = request.form.get('value','').strip()
    for s in DATA_STORE["custom_settings"]:
        if s["id"] == sid: s["key"] = key; s["value"] = value; break
    save_data_store()
    return redirect(url_for('index'))
 
@app.route('/admin/delete_setting/<sid>')
def admin_delete_setting(sid):
    if 'user' not in session or not is_admin_user(session['user']): return abort(403)
    DATA_STORE["custom_settings"] = [s for s in DATA_STORE["custom_settings"] if s["id"] != sid]
    save_data_store()
    return redirect(url_for('index'))
 
# ═══════════════════════════════════════════════════════════
#  ROUTES – Admin: User Management
# ═══════════════════════════════════════════════════════════
 
@app.route('/admin/ban_user/<email_id>')
def admin_ban_user(email_id):
    if 'user' not in session or not is_admin_user(session['user']): return abort(403)
    if email_id in DATA_STORE["users"]:
        DATA_STORE["users"][email_id]["banned"] = True
        save_data_store()
    return redirect(url_for('index'))
 
@app.route('/admin/unban_user/<email_id>')
def admin_unban_user(email_id):
    if 'user' not in session or not is_admin_user(session['user']): return abort(403)
    if email_id in DATA_STORE["users"]:
        DATA_STORE["users"][email_id]["banned"] = False
        save_data_store()
    return redirect(url_for('index'))
 
@app.route('/admin/delete_user/<email_id>')
def admin_delete_user(email_id):
    if 'user' not in session or not is_owner(session['user']): return abort(403)
    if email_id == "admin@outlook.vj": return abort(400)
    if email_id in DATA_STORE["users"]:
        del DATA_STORE["users"][email_id]
        DATA_STORE["active_servers"] = [s for s in DATA_STORE["active_servers"] if s['owner'] != email_id]
        save_data_store()
    return redirect(url_for('index'))
 
@app.route('/admin/set_user_role', methods=['POST'])
def admin_set_user_role():
    if 'user' not in session or not is_owner(session['user']): return abort(403)
    email  = request.form.get('email','').strip()
    role   = request.form.get('role','user').strip()
    if email == "admin@outlook.vj": return abort(400)  # Cannot change owner role
    if role not in ["user","staff","manager"]: return abort(400)
    if email in DATA_STORE["users"]:
        DATA_STORE["users"][email]["role"] = role
        save_data_store()
    return redirect(url_for('index'))
 
# ═══════════════════════════════════════════════════════════
#  ROUTES – Admin: Ad Management
# ═══════════════════════════════════════════════════════════
 
@app.route('/admin/toggle_ad_system', methods=['POST'])
def admin_toggle_ad_system():
    if 'user' not in session or not is_owner(session['user']): return abort(403)
    ad_type = request.form.get('type')
    if ad_type == 'banner':
        DATA_STORE["ad_config"]["banner_enabled"] = not DATA_STORE["ad_config"].get("banner_enabled", True)
    elif ad_type == 'notif':
        DATA_STORE["ad_config"]["notif_enabled"] = not DATA_STORE["ad_config"].get("notif_enabled", True)
    save_data_store()
    return redirect(url_for('index'))
 
@app.route('/admin/add_network_ad', methods=['POST'])
def admin_add_network_ad():
    if 'user' not in session or not is_owner(session['user']): return abort(403)
    name        = request.form.get('name','').strip()
    ad_type     = request.form.get('ad_type','other').strip()
    script_code = request.form.get('script_code','').strip()
    if name and script_code:
        DATA_STORE["ad_config"]["network_ads"].append({
            "id": f"nad-{uuid.uuid4().hex[:8]}",
            "name": name,
            "ad_type": ad_type,
            "script_code": script_code,
            "enabled": True
        })
        save_data_store()
    return redirect(url_for('index'))
 
@app.route('/admin/upload_own_ad', methods=['POST'])
def admin_upload_own_ad():
    if 'user' not in session or not is_owner(session['user']): return abort(403)
    title = request.form.get('title','').strip()
    link  = request.form.get('link','').strip()
    img   = request.files.get('ad_image')
    if img and img.filename != '':
        ad_id   = f"oad-{uuid.uuid4().hex[:8]}"
        img_ext = os.path.splitext(img.filename)[1].lower() or ".png"
        img_path = os.path.join(AD_IMAGES_FOLDER, f"{ad_id}{img_ext}")
        img.save(img_path)
        DATA_STORE["ad_config"]["own_ads"].append({
            "id": ad_id,
            "title": title,
            "link": link,
            "img_ext": img_ext,
            "enabled": True
        })
        save_data_store()
    return redirect(url_for('index'))
 
@app.route('/ad_image/<ad_id>')
def serve_ad_image(ad_id):
    for ad in DATA_STORE["ad_config"].get("own_ads", []):
        if ad["id"] == ad_id:
            img_ext  = ad.get("img_ext", ".png")
            img_path = os.path.join(AD_IMAGES_FOLDER, f"{ad_id}{img_ext}")
            if os.path.exists(img_path):
                mimetype, _ = mimetypes.guess_type(f"x{img_ext}")
                with open(img_path, "rb") as f: return Response(f.read(), mimetype=mimetype or "image/png")
    return abort(404)
 
@app.route('/admin/toggle_ad/<ad_cat>/<ad_id>')
def admin_toggle_ad(ad_cat, ad_id):
    if 'user' not in session or not is_owner(session['user']): return abort(403)
    key = "network_ads" if ad_cat == "net" else "own_ads"
    for ad in DATA_STORE["ad_config"].get(key, []):
        if ad["id"] == ad_id:
            ad["enabled"] = not ad.get("enabled", True); break
    save_data_store()
    return redirect(url_for('index'))
 
@app.route('/admin/delete_ad/<ad_cat>/<ad_id>')
def admin_delete_ad(ad_cat, ad_id):
    if 'user' not in session or not is_owner(session['user']): return abort(403)
    key = "network_ads" if ad_cat == "net" else "own_ads"
    DATA_STORE["ad_config"][key] = [a for a in DATA_STORE["ad_config"].get(key, []) if a["id"] != ad_id]
    save_data_store()
    return redirect(url_for('index'))
 
@app.route('/admin/save_recaptcha_config', methods=['POST'])
def admin_save_recaptcha_config():
    if 'user' not in session or not is_owner(session['user']): return abort(403)
    DATA_STORE["ad_config"]["recaptcha_site_key"]   = request.form.get('site_key','').strip()
    DATA_STORE["ad_config"]["recaptcha_secret_key"] = request.form.get('secret_key','').strip()
    save_data_store()
    return redirect(url_for('index'))
 
# ═══════════════════════════════════════════════════════════
#  ROUTES – API Key Management
# ═══════════════════════════════════════════════════════════
 
@app.route('/api/reveal_api_key', methods=['POST'])
def api_reveal_api_key():
    if 'user' not in session: return jsonify({"error": "Not authenticated"}), 401
    payload = request.get_json(silent=True) or {}
    token   = payload.get("token", "")
    if not verify_recaptcha_token(token):
        return jsonify({"error": "reCAPTCHA verification failed"}), 403
    user_email = session['user']
    api_key = DATA_STORE["users"].get(user_email, {}).get("api_key", "")
    # Log the reveal
    log_entry = f"[{datetime.utcnow().strftime('%Y-%m-%d %H:%M:%S UTC')}] Key viewed from IP {request.remote_addr}"
    if "api_key_logs" not in DATA_STORE["users"][user_email]:
        DATA_STORE["users"][user_email]["api_key_logs"] = []
    DATA_STORE["users"][user_email]["api_key_logs"].insert(0, log_entry)
    DATA_STORE["users"][user_email]["api_key_logs"] = DATA_STORE["users"][user_email]["api_key_logs"][:50]
    save_data_store()
    return jsonify({"api_key": api_key})
 
@app.route('/api/regenerate_api_key', methods=['POST'])
def api_regenerate_api_key():
    if 'user' not in session: return jsonify({"error": "Not authenticated"}), 401
    user_email = session['user']
    new_key = uuid.uuid4().hex[:16]
    DATA_STORE["users"][user_email]["api_key"] = new_key
    log_entry = f"[{datetime.utcnow().strftime('%Y-%m-%d %H:%M:%S UTC')}] Key regenerated from IP {request.remote_addr}"
    if "api_key_logs" not in DATA_STORE["users"][user_email]:
        DATA_STORE["users"][user_email]["api_key_logs"] = []
    DATA_STORE["users"][user_email]["api_key_logs"].insert(0, log_entry)
    DATA_STORE["users"][user_email]["api_key_logs"] = DATA_STORE["users"][user_email]["api_key_logs"][:50]
    save_data_store()
    return jsonify({"api_key": new_key})
 
@app.route('/api/get_key_logs')
def api_get_key_logs():
    if 'user' not in session: return jsonify([]), 401
    logs = DATA_STORE["users"].get(session['user'], {}).get("api_key_logs", [])
    return jsonify(logs)
 
# ═══════════════════════════════════════════════════════════
#  ROUTES – Core Auth
# ═══════════════════════════════════════════════════════════
 
@app.route('/')
def index():
    shared_files = sorted(os.listdir(SHARED_FILES_FOLDER)) if os.path.exists(SHARED_FILES_FOLDER) else []
    if 'user' in session:
        user_email = session['user']
        # Check if session is still valid and user exists
        if user_email not in DATA_STORE["users"]:
            session.clear()
            return redirect(url_for('index'))
        if DATA_STORE["users"][user_email].get("banned"):
            session.clear()
            session['auth_error'] = "Your account has been suspended."
            return redirect(url_for('index'))
 
        is_admin   = is_admin_user(user_email)
        is_staff   = is_staff_user(user_email)
        user_role  = DATA_STORE["users"].get(user_email, {}).get("role", "user")
        user_servers = DATA_STORE["active_servers"] if is_admin else [s for s in DATA_STORE["active_servers"] if s['owner'] == user_email]
        deploy_error = session.pop('deploy_error', None)
        rc_key = DATA_STORE["ad_config"].get("recaptcha_site_key","")
 
        full_page = BASE_LAYOUT.replace("__CONTENT__", DASHBOARD_CONTENT)
        return render_template_string(
            full_page,
            servers=user_servers,
            public_url=PUBLIC_TUNNEL_URL,
            shared_files=shared_files,
            current_root=request.url_root.rstrip('/'),
            global_users=DATA_STORE["users"],
            system_controls=DATA_STORE.get("system_controls", []),
            custom_settings=DATA_STORE.get("custom_settings", []),
            ad_config=DATA_STORE.get("ad_config", {}),
            is_staff=is_staff,
            user_role=user_role,
            live_count=get_live_count(),
            total_users=len(DATA_STORE["users"]),
            deploy_error=deploy_error,
            rcaptcha_site_key=rc_key,
            ad_js=build_ad_js(banner_in_dash=True)
        )
 
    error_msg = session.pop('auth_error', None)
    full_page = BASE_LAYOUT.replace("__CONTENT__", LOGIN_CONTENT)
    rc_key = DATA_STORE["ad_config"].get("recaptcha_site_key","")
    return render_template_string(full_page, error_msg=error_msg, shared_files=shared_files,
        system_controls=[], custom_settings=[], user_role=None,
        live_count=get_live_count(), total_users=len(DATA_STORE["users"]),
        rcaptcha_site_key=rc_key,
        ad_js=build_ad_js(banner_in_dash=False))
 
@app.route('/view_register')
def view_register():
    if 'user' in session: return redirect(url_for('index'))
    total = len(DATA_STORE["users"])
    if total >= MAX_TOTAL_USERS:
        return render_template_string(SERVER_FULL_PAGE, total_users=total), 503
    shared_files = sorted(os.listdir(SHARED_FILES_FOLDER)) if os.path.exists(SHARED_FILES_FOLDER) else []
    error_msg = session.pop('auth_error', None)
    full_page = BASE_LAYOUT.replace("__CONTENT__", REGISTER_CONTENT)
    rc_key = DATA_STORE["ad_config"].get("recaptcha_site_key","")
    return render_template_string(full_page, error_msg=error_msg, shared_files=shared_files,
        system_controls=[], custom_settings=[], user_role=None,
        live_count=get_live_count(), total_users=len(DATA_STORE["users"]),
        rcaptcha_site_key=rc_key,
        ad_js=build_ad_js(banner_in_dash=False))
 
@app.route('/register', methods=['POST'])
def register():
    email    = request.form.get('email','').strip()
    password = request.form.get('password','').strip()
    if not email or not password:
        session['auth_error'] = "Email and password cannot be empty."
        return redirect(url_for('view_register'))
    if email in DATA_STORE["users"]:
        session['auth_error'] = "Partition already exists with this email."
        return redirect(url_for('view_register'))
    if len(DATA_STORE["users"]) >= MAX_TOTAL_USERS:
        return render_template_string(SERVER_FULL_PAGE, total_users=len(DATA_STORE["users"])), 503
    DATA_STORE["users"][email] = {
        "password": generate_password_hash(password),
        "api_key": uuid.uuid4().hex[:16],
        "banned": False,
        "role": "user",
        "api_key_logs": []
    }
    save_data_store()
    session.permanent = True
    session['user'] = email
    active_sessions[email] = time.time()
    return redirect(url_for('index'))
 
@app.route('/login', methods=['POST'])
def login():
    email    = request.form.get('email','').strip()
    password = request.form.get('password','').strip()
    if email not in DATA_STORE["users"]:
        session['auth_error'] = "User not found. Please register."
        return redirect(url_for('index'))
    if DATA_STORE["users"][email].get("banned"):
        session['auth_error'] = "Authorization Refused. Account suspended."
        return redirect(url_for('index'))
    # Concurrent user check (skip for admin)
    if not is_owner(email):
        live = get_live_count()
        if live >= MAX_CONCURRENT_USERS and email not in active_sessions:
            return render_template_string(SERVER_FULL_PAGE, total_users=len(DATA_STORE["users"])), 503
    if check_password_hash(DATA_STORE["users"][email]["password"], password):
        session.permanent = True
        session['user']   = email
        active_sessions[email] = time.time()
        return redirect(url_for('index'))
    else:
        session['auth_error'] = "Access Passkey Authorization Failed."
        return redirect(url_for('index'))
 
@app.route('/login_with_key', methods=['POST'])
def login_with_key():
    api_key = request.form.get('api_key','').strip()
    if not api_key:
        session['auth_error'] = "API key cannot be empty."
        return redirect(url_for('index'))
    # Find user with this API key
    found_email = None
    for email, udata in DATA_STORE["users"].items():
        if udata.get("api_key") == api_key:
            found_email = email; break
    if not found_email:
        session['auth_error'] = "Invalid API key. No account found."
        return redirect(url_for('index'))
    if DATA_STORE["users"][found_email].get("banned"):
        session['auth_error'] = "Account suspended."
        return redirect(url_for('index'))
    # Concurrent check
    if not is_owner(found_email):
        live = get_live_count()
        if live >= MAX_CONCURRENT_USERS and found_email not in active_sessions:
            return render_template_string(SERVER_FULL_PAGE, total_users=len(DATA_STORE["users"])), 503
    session.permanent = True
    session['user']   = found_email
    active_sessions[found_email] = time.time()
    # Log this API key login
    log_entry = f"[{datetime.utcnow().strftime('%Y-%m-%d %H:%M:%S UTC')}] API Key login from IP {request.remote_addr}"
    if "api_key_logs" not in DATA_STORE["users"][found_email]:
        DATA_STORE["users"][found_email]["api_key_logs"] = []
    DATA_STORE["users"][found_email]["api_key_logs"].insert(0, log_entry)
    DATA_STORE["users"][found_email]["api_key_logs"] = DATA_STORE["users"][found_email]["api_key_logs"][:50]
    save_data_store()
    return redirect(url_for('index'))
 
@app.route('/deploy', methods=['POST'])
def deploy():
    if 'user' not in session: return redirect(url_for('index'))
    user_email     = session['user']
    user_is_admin  = is_admin_user(user_email)
    server_name    = request.form.get('name','').strip().lower().replace(" ", "-")
    server_type    = request.form.get('type')
    server_id      = f"srv-{uuid.uuid4().hex[:6]}"
 
    # Non-admin restrictions
    if not user_is_admin:
        if len(server_name) > 15:
            session['deploy_error'] = "Server name must be 15 characters or less."
            return redirect(url_for('index'))
        if len(server_name) == 0:
            session['deploy_error'] = "Server name cannot be empty."
            return redirect(url_for('index'))
 
    new_server = {"id": server_id, "owner": user_email, "name": server_name,
                  "type": server_type, "status": "Live"}
 
    if server_type == "website":
        file = request.files.get('site_file')
        if not file or file.filename == '':
            session['deploy_error'] = "Please upload a file."
            return redirect(url_for('index'))
 
        if not user_is_admin:
            # Check file extension
            fname = file.filename.lower()
            allowed_exts = {'.html', '.htm', '.css', '.txt', '.zip'}
            file_ext = os.path.splitext(fname)[1]
            if file_ext not in allowed_exts:
                session['deploy_error'] = f"File type '{file_ext}' not allowed. Users can only upload: HTML, CSS, TXT (or ZIP of those)."
                return redirect(url_for('index'))
            # Check file size (40MB)
            file.seek(0, 2)
            file_size = file.tell()
            file.seek(0)
            if file_size > 40 * 1024 * 1024:
                session['deploy_error'] = "File too large. Maximum size for users is 40MB."
                return redirect(url_for('index'))
            # If ZIP, validate contents
            if file_ext == '.zip':
                file_bytes = file.read()
                file.seek(0)
                try:
                    with zipfile.ZipFile(io.BytesIO(file_bytes)) as zf:
                        for zname in zf.namelist():
                            if zname.endswith('/'): continue
                            zext = os.path.splitext(zname)[1].lower()
                            if zext and zext not in {'.html','.htm','.css','.txt'}:
                                session['deploy_error'] = f"ZIP contains disallowed file type: '{zext}'. Only HTML, CSS, TXT allowed."
                                return redirect(url_for('index'))
                except zipfile.BadZipFile:
                    session['deploy_error'] = "Invalid ZIP file."
                    return redirect(url_for('index'))
 
        server_dir = os.path.join(UPLOAD_FOLDER, server_id)
        os.makedirs(server_dir, exist_ok=True)
        file_path = os.path.join(server_dir, file.filename)
        file.save(file_path)
        if file.filename.lower().endswith('.zip'):
            try:
                with zipfile.ZipFile(file_path, 'r') as zr: zr.extractall(server_dir)
                os.remove(file_path)
            except: pass
        new_server["path"] = server_dir
 
    elif server_type == "secure_tunnel":
        target_url = request.form.get('target_url','').strip()
        if target_url and not target_url.startswith(("http://","https://")):
            target_url = "https://" + target_url
        new_server["target_url"] = target_url
 
    DATA_STORE["active_servers"].append(new_server)
    save_data_store()
    return redirect(url_for('index'))
 
@app.route('/toggle/<srv_id>')
def toggle_server(srv_id):
    if 'user' not in session: return redirect(url_for('index'))
    is_admin = is_admin_user(session['user'])
    for server in DATA_STORE["active_servers"]:
        if server['id'] == srv_id and (server['owner'] == session['user'] or is_admin):
            server['status'] = "Live" if server['status'] == "Stopped" else "Stopped"
    save_data_store()
    return redirect(url_for('index'))
 
@app.route('/destroy/<srv_id>')
def destroy_server(srv_id):
    if 'user' not in session: return redirect(url_for('index'))
    is_admin = is_admin_user(session['user'])
    for server in DATA_STORE["active_servers"]:
        if server['id'] == srv_id and (server['owner'] == session['user'] or is_admin):
            if server.get("type") == "website" and server.get("path") and os.path.exists(server['path']):
                shutil.rmtree(server['path'])
    DATA_STORE["active_servers"] = [s for s in DATA_STORE["active_servers"]
        if not (s['id'] == srv_id and (s['owner'] == session['user'] or is_admin))]
    save_data_store()
    return redirect(url_for('index'))
 
@app.route('/logout')
def logout():
    email = session.get('user')
    if email and email in active_sessions:
        del active_sessions[email]
    session.clear()
    return redirect(url_for('index'))
 
# ═══════════════════════════════════════════════════════════
#  TUNNEL
# ═══════════════════════════════════════════════════════════
 
# ═══════════════════════════════════════════════════════════
#  REPLIT INTERFACE & RUNNER
# ═══════════════════════════════════════════════════════════

PUBLIC_TUNNEL_URL = ""

if __name__ == "__main__":
    import threading
    
    # We no longer need the background SSH localhost.run script 
    # because Replit natively provisions an enterprise web URL for us!
    print("[+] Initializing Flask Environment inside Replit Sandbox...")

    try:
        # Replit requires the host to be "0.0.0.0" and assigns traffic through port 8080
        print("[+] Launching Production Web Core on Port 8080...")
        app.run(host="0.0.0.0", port=8080, debug=False, use_reloader=False)
    except Exception as flask_err:
        print(f"[-] Web Server failed to start: {flask_err}")