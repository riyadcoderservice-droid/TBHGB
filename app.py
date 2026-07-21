# ============================================================
# COMBINED APP.PY - BD ADMIN PAID SPAM TOOLS
# app.py (Room Spam + Friend Request) + main.py (All Badge + Group Invite)
# একটি UID দিলে চারটা একসাথে কাজ করবে:
#   1. All Badge Spam
#   2. Group/Squad Invite
#   3. Room Spam
#   4. Friend Request Spam
# ============================================================

import os, time, json, random, socket, threading, asyncio, ssl
from datetime import datetime
from flask import Flask, render_template_string, request, jsonify, session, redirect, url_for
from functools import wraps
from Crypto.Cipher import AES
from Crypto.Util.Padding import pad

# ---- JwtGen (app.py থেকে - auth flow এর জন্য) ----
from JwtGen import (
    GeNeRaTeAccEss, EncRypTMajoRLoGin, MajorLogin, DecRypTMajoRLoGin,
    GetLoginData, DecRypTLoGinDaTa, xAuThSTarTuP
)

# ---- Friend Request (app.py থেকে) ----
import requests
import urllib3
from byte import Encrypt_ID, encrypt_api
from xH import gJwt

# ---- xC4 (main.py থেকে - Squad Invite + xBunnEr) ----
try:
    from xC4 import OpEnSq, cHSq, SEnd_InV, ExiT, xBunnEr
    XC4_AVAILABLE = True
except ImportError:
    XC4_AVAILABLE = False
    print("[WARN] xC4 not found — Squad Invite disabled")

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

app = Flask(__name__)
app.secret_key = os.urandom(24)

# ============================================================
# CONFIG
# ============================================================
PROFILE_PIC  = "https://i.ibb.co.com/p6xCCh55/IMG-20260701-185837.jpg"
MUSIC_FILE   = "https://files.catbox.moe/ua29li.mp4"
ADMIN_USER   = "@apon"
ADMIN_PASS   = "1020"

# Badge list (main.py থেকে)
BADGES = {
    "s1": (1048576,  "Craftland"),
    "s2": (32768,    "V-Badge"),
    "s3": (2048,     "Moderator"),
    "s4": (64,       "Small V-Badge"),
    "s5": (262144,   "Pro Badge"),
}

print("=" * 60)
print(f"[CONFIG] Profile Pic : {PROFILE_PIC}")
print(f"[CONFIG] Music File  : {MUSIC_FILE}")
print(f"[CONFIG] xC4 Module  : {'OK' if XC4_AVAILABLE else 'NOT FOUND'}")
print("=" * 60)

# ============================================================
# GLOBAL STATE
# ============================================================
connected_clients      = {}            # room.txt এর persistent TCP clients
connected_clients_lock = threading.Lock()

active_spam_targets    = {}            # { uid: { running, stats, username, ... } }
active_spam_lock       = threading.Lock()

friend_accounts        = []
friend_accounts_lock   = threading.Lock()
friend_jwt_tokens      = {}
friend_jwt_lock        = threading.Lock()

users_db               = {}
user_activities        = {}            # { username: { targets, start_times } }

# ============================================================
# USER MANAGEMENT
# ============================================================
def load_users():
    global users_db
    try:
        with open("users.json", "r", encoding="utf-8") as f:
            users_db = json.load(f)
    except:
        users_db = {}

def save_users():
    with open("users.json", "w", encoding="utf-8") as f:
        json.dump(users_db, f, indent=2)

def require_login(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if 'user' not in session:
            return redirect(url_for('login_page'))
        username = session['user']
        if username not in users_db or not users_db[username].get('approved', False):
            return redirect(url_for('pending_page'))
        return f(*args, **kwargs)
    return decorated

def require_admin(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if 'admin' not in session:
            return redirect(url_for('admin_login_page'))
        return f(*args, **kwargs)
    return decorated

load_users()

# ============================================================
# ASYNC HELPER (threading থেকে async function চালানোর জন্য)
# ============================================================
def _run_async(coro):
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()

# ============================================================
# ACCOUNT FILE LOADERS
# ============================================================
def load_badge_accounts():
    """account.txt — Badge Spam + Squad Invite এর জন্য"""
    accounts = []
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "account.txt")
    if not os.path.exists(path):
        with open(path, "w", encoding="utf-8") as f:
            f.write("# Format: uid:password\n")
        return accounts
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if ":" in line:
                u, p = line.split(":", 1)
                accounts.append((u.strip(), p.strip()))
    return accounts

def load_room_accounts():
    """room.txt — Room Spam এর জন্য"""
    accounts = []
    try:
        with open("room.txt", "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line and ":" in line and not line.startswith("#"):
                    uid, pwd = line.split(":", 1)
                    accounts.append((uid.strip(), pwd.strip()))
    except FileNotFoundError:
        print("[WARN] room.txt not found")
    return accounts

def Load_Friend_Accounts():
    """friend.txt — Friend Request Spam এর জন্য"""
    accounts = []
    try:
        with open("friend.txt", "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                if ":" in line:
                    parts = line.split(":", 1)
                    accounts.append((parts[0].strip(), parts[1].strip()))
    except FileNotFoundError:
        print("[WARN] friend.txt not found")
    return accounts

# ============================================================
# PACKET BUILDING FUNCTIONS
# ============================================================
def EnC_Uid(H):
    e, H = [], int(H)
    while H:
        e.append((H & 0x7F) | (0x80 if H > 0x7F else 0))
        H >>= 7
    return bytes(e).hex()

def CrEaTe_ProTo(fields):
    def EnC_Vr(N):
        if N < 0:
            return b''
        H = []
        while True:
            b = N & 0x7F
            N >>= 7
            if N:
                b |= 0x80
            H.append(b)
            if not N:
                break
        return bytes(H)
    def CrEaTe_VarianT(field_number, value):
        field_header = (field_number << 3) | 0
        return EnC_Vr(field_header) + EnC_Vr(value)
    def CrEaTe_LenGTh(field_number, value):
        field_header = (field_number << 3) | 2
        encoded_value = value.encode() if isinstance(value, str) else value
        return EnC_Vr(field_header) + EnC_Vr(len(encoded_value)) + encoded_value

    packet = bytearray()
    for field, value in fields.items():
        if isinstance(value, dict):
            nested = CrEaTe_ProTo(value)
            packet.extend(CrEaTe_LenGTh(field, bytes(nested)))
        elif isinstance(value, int):
            packet.extend(CrEaTe_VarianT(field, value))
        elif isinstance(value, (str, bytes)):
            packet.extend(CrEaTe_LenGTh(field, value))
    return bytes(packet)

def GeneRaTePk(Pk, N, K, V):
    def EnC_PacKeT(HeX, K, V):
        return AES.new(K, AES.MODE_CBC, V).encrypt(pad(bytes.fromhex(HeX), 16)).hex()
    def DecodE_HeX(H):
        return hex(H)[2:].zfill(2)
    PkEnc = EnC_PacKeT(Pk, K, V)
    _ = DecodE_HeX(len(PkEnc) // 2)
    if   len(_) == 2: HeadEr = N + "000000"
    elif len(_) == 3: HeadEr = N + "00000"
    elif len(_) == 4: HeadEr = N + "0000"
    elif len(_) == 5: HeadEr = N + "000"
    else:             HeadEr = N + "000000"
    return bytes.fromhex(HeadEr + _ + PkEnc)

# ---- Room Spam Packets ----
def openroom(K, V):
    fields = {
        1: 2,
        2: {
            1: 1, 2: 15, 3: 5, 4: "[FFFF00]BD ADMIN", 5: "1", 6: 12, 7: 1, 8: 1, 9: 1,
            11: 1, 12: 2, 14: 36981056,
            15: {1: "IDC3", 2: 126, 3: "ME"},
            16: "\u0001\u0003\u0004\u0007\t\n\u000b\u0012\u000f\u000e\u0016\u0019\u001a \u001d",
            18: 2368584, 27: 1, 34: "\u0000\u0001", 40: "en", 48: 1,
            49: {1: 21}, 50: {1: 36981056, 2: 2368584, 5: 2}
        }
    }
    return GeneRaTePk(CrEaTe_ProTo(fields).hex(), '0E15', K, V)

def spmroom(K, V, uid):
    fields = {1: 22, 2: {1: int(uid)}}
    return GeneRaTePk(CrEaTe_ProTo(fields).hex(), '0E15', K, V)

# ---- Badge Spam Packet (main.py থেকে, sync version) ----
def build_badge_packet(target_uid, badge_value, key, iv, region="BD"):
    try:
        if XC4_AVAILABLE:
            avatar_id = int(_run_async(xBunnEr()))
        else:
            avatar_id = random.randint(200000000, 299999999)
    except:
        avatar_id = random.randint(200000000, 299999999)

    fields = {
        1: 33,
        2: {
            1:  int(target_uid),
            2:  region.upper(),
            3:  1,
            4:  1,
            5:  bytes([1, 7, 9, 10, 11, 18, 25, 26, 32]),
            6:  "TG:[C][B][FF0000] @BD_ADMIN_CODER",
            7:  330,
            8:  1000,
            10: region.upper(),
            11: bytes([49,97,99,52,98,56,48,101,99,102,48,52,55,56,97,52,
                       52,50,48,51,98,102,56,102,97,99,54,49,50,48,102,53]),
            12: 1,
            13: int(target_uid),
            14: {1: 2203434355, 2: 8,
                 3: b"\x10\x15\x08\x0A\x0B\x13\x0C\x0F\x11\x04\x07\x02\x03\x0D\x0E\x12\x01\x05\x06"},
            16: 1,
            17: 1,
            18: 312,
            19: 46,
            23: bytes([16, 1, 24, 1]),
            24: avatar_id,
            26: {},
            27: {1: 11, 2: 12999994075, 3: 9999},
            28: {},
            31: {1: 1, 2: int(badge_value)},
            32: int(badge_value),
            34: {1: int(target_uid), 2: 8,
                 3: b"\x0F\x06\x15\x08\x0A\x0B\x13\x0C\x11\x04\x0E\x14\x07\x02\x01\x05\x10\x03\x0D\x12"}
        },
        10: "en",
        13: {2: 1, 3: 1}
    }
    return GeneRaTePk(CrEaTe_ProTo(fields).hex(), "0519", key, iv)

# ---- Squad/Group Invite Packets (main.py থেকে, xC4 ব্যবহার করে) ----
def build_squad_packets(target_uid, key, iv, region="BD"):
    if not XC4_AVAILABLE:
        return []
    try:
        return [
            _run_async(OpEnSq(key, iv, region)),
            _run_async(cHSq(5, int(target_uid), key, iv, region)),
            _run_async(SEnd_InV(5, int(target_uid), key, iv, region)),
            _run_async(ExiT(None, key, iv)),
        ]
    except Exception as e:
        print(f"[Squad] Packet error: {e}")
        return []

# ============================================================
# STATS HELPER
# ============================================================
def _inc_stat(target_uid, method, count=1):
    with active_spam_lock:
        if target_uid in active_spam_targets:
            s = active_spam_targets[target_uid]["stats"]
            s[method] = s.get(method, 0) + count
            s["total"] = s.get("total", 0) + count

def _add_log(target_uid, msg, level="info"):
    ts = datetime.now().strftime("%H:%M:%S")
    entry = {"ts": ts, "msg": msg, "level": level}
    with active_spam_lock:
        if target_uid in active_spam_targets:
            logs = active_spam_targets[target_uid].setdefault("logs", [])
            logs.append(entry)
            if len(logs) > 150:
                active_spam_targets[target_uid]["logs"] = logs[-150:]

# ============================================================
# AUTH FLOW (JwtGen ব্যবহার করে — account.txt এর bot এর জন্য)
# ============================================================
def _authenticate_bot(bot_uid, bot_password):
    """
    Returns (key, iv, online_ip, online_port, auth_token) or None on failure
    """
    try:
        open_id, access_token = _run_async(GeNeRaTeAccEss(bot_uid, bot_password))
        if not open_id or not access_token:
            return None

        payload     = _run_async(EncRypTMajoRLoGin(open_id, access_token))
        login_res   = _run_async(MajorLogin(payload))
        if not login_res:
            return None

        dec          = _run_async(DecRypTMajoRLoGin(login_res))
        key          = dec.key
        iv           = dec.iv
        token        = dec.token
        timestamp    = dec.timestamp
        account_uid  = dec.account_uid

        login_data   = _run_async(GetLoginData(dec.url, payload, token))
        if not login_data:
            return None

        ports        = _run_async(DecRypTLoGinDaTa(login_data))
        online_ip, online_port = ports.Online_IP_Port.split(":")

        auth_token   = _run_async(xAuThSTarTuP(
            int(account_uid), token, int(timestamp), key, iv
        ))
        return (key, iv, online_ip, int(online_port), auth_token)
    except Exception as e:
        print(f"[Auth] {bot_uid} failed: {e}")
        return None

def _connect_tcp(online_ip, online_port, auth_token):
    """TCP connection তৈরি করে"""
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(15)
        sock.connect((online_ip, online_port))
        sock.send(bytes.fromhex(auth_token))
        resp = sock.recv(4096)
        if not resp:
            sock.close()
            return None
        return sock
    except Exception as e:
        print(f"[TCP] Connect error: {e}")
        return None

# ============================================================
# METHOD 1 + 2: BADGE SPAM + SQUAD INVITE WORKER
# (account.txt থেকে প্রতিটি bot দিয়ে badge + squad একসাথে)
# ============================================================
def badge_squad_worker(target_uid, badges_str, fast_mode):
    region  = "BD"
    delay_b = 0.2 if fast_mode else 0.6   # badge delay
    delay_s = 0.15                          # squad packet delay

    badges_list = badges_str.split(",") if badges_str and badges_str != "all" else list(BADGES.keys())
    if "all" in badges_list:
        badges_list = list(BADGES.keys())

    _add_log(target_uid, f"🚀 [M1+M2] Badge+Squad started (Fast:{fast_mode})", "success")

    while active_spam_targets.get(target_uid, {}).get("running", False):
        accounts = load_badge_accounts()
        if not accounts:
            _add_log(target_uid, "❌ account.txt empty", "error")
            time.sleep(5)
            continue

        for bot_uid, bot_pass in accounts:
            if not active_spam_targets.get(target_uid, {}).get("running", False):
                break
            try:
                result = _authenticate_bot(bot_uid, bot_pass)
                if not result:
                    _add_log(target_uid, f"[-] Auth fail: {bot_uid}", "error")
                    continue

                key, iv, online_ip, online_port, auth_token = result
                sock = _connect_tcp(online_ip, online_port, auth_token)
                if not sock:
                    continue

                try:
                    # ── Method 1: All Badge Spam ──
                    for badge_key in badges_list:
                        if not active_spam_targets.get(target_uid, {}).get("running", False):
                            break
                        badge_val, badge_label = BADGES.get(badge_key, (None, badge_key))
                        if not badge_val:
                            continue
                        pkt = build_badge_packet(target_uid, badge_val, key, iv, region)
                        if pkt:
                            sock.send(pkt)
                            _inc_stat(target_uid, "badge")
                            _add_log(target_uid, f"   🏅 [{bot_uid}] Badge: {badge_label}", "success")
                        time.sleep(delay_b)

                    # ── Method 2: Squad/Group Invite ──
                    sq_pkts = build_squad_packets(target_uid, key, iv, region)
                    sent = 0
                    for pkt in sq_pkts:
                        if pkt:
                            sock.send(pkt)
                            sent += 1
                            time.sleep(delay_s)
                    if sent:
                        _inc_stat(target_uid, "squad", sent)
                        _add_log(target_uid, f"   👥 [{bot_uid}] Squad Invite sent ({sent} pkts)", "success")

                finally:
                    try:
                        sock.close()
                    except:
                        pass

            except Exception as e:
                _add_log(target_uid, f"[-] {bot_uid}: {e}", "error")

            time.sleep(0.5 if fast_mode else 1.0)

        time.sleep(1.0)

    _add_log(target_uid, "⏹️ [M1+M2] Badge+Squad stopped", "info")

# ============================================================
# METHOD 3: ROOM SPAM WORKER
# (room.txt থেকে persistent TCP connection দিয়ে room এ spam)
# ============================================================
class FF_Client:
    def __init__(self, uid, password):
        self.uid             = uid
        self.password        = password
        self.key             = None
        self.iv              = None
        self.online_sock     = None
        self.running         = False
        self._need_reconnect = False
        threading.Thread(target=self._connect, daemon=True).start()

    def _connect(self):
        result = _authenticate_bot(self.uid, self.password)
        if not result:
            print(f"[-] {self.uid} auth failed")
            return
        key, iv, online_ip, online_port, auth_token = result
        self.key, self.iv = key, iv
        sock = _connect_tcp(online_ip, online_port, auth_token)
        if not sock:
            return
        self.online_sock     = sock
        self.running         = True
        self._need_reconnect = False
        with connected_clients_lock:
            connected_clients[self.uid] = self
            print(f"[+] Room client {self.uid} online. Total: {len(connected_clients)}")
        threading.Thread(target=self._reader, daemon=True).start()

    def reconnect(self):
        if self.online_sock:
            try:
                self.online_sock.close()
            except:
                pass
        self.running = False
        self._connect()

    def _reader(self, ):
        while self.running:
            try:
                data = self.online_sock.recv(4096)
                if not data:
                    break
            except:
                break
        self.running         = True
        self._need_reconnect = True


def room_spam_send(target_uid):
    """Connected FF_Clients দিয়ে target UID তে room spam পাঠায়"""
    with connected_clients_lock:
        clients = list(connected_clients.values())
    for client in clients:
        if not client.online_sock or client._need_reconnect:
            threading.Thread(target=client.reconnect, daemon=True).start()
            continue
        try:
            client.online_sock.send(openroom(client.key, client.iv))
            time.sleep(1.0)
            for _ in range(10):
                client.online_sock.send(spmroom(client.key, client.iv, target_uid))
                time.sleep(0.2)
            _inc_stat(target_uid, "room", 11)
            _add_log(target_uid, f"   🏠 [{client.uid}] Room spam sent", "success")
        except Exception as e:
            _add_log(target_uid, f"   [Room] {client.uid}: {e}", "error")
            client._need_reconnect = True


def room_spam_worker(target_uid):
    _add_log(target_uid, "🏠 [M3] Room Spam started", "success")
    while active_spam_targets.get(target_uid, {}).get("running", False):
        room_spam_send(target_uid)
        time.sleep(3.0)
    _add_log(target_uid, "⏹️ [M3] Room Spam stopped", "info")

# ============================================================
# METHOD 4: FRIEND REQUEST SPAM WORKER
# (friend.txt থেকে JWT token দিয়ে friend request পাঠায়)
# ============================================================
FRIEND_HEADERS = {
    "X-Unity-Version": "2018.4.11f1",
    "X-GA": "v1 1",
    "ReleaseVersion": "OB54",
    "Content-Type": "application/x-www-form-urlencoded",
    "User-Agent": "Dalvik/2.1.0"
}

def _send_friend_request(target_uid, token):
    try:
        enc_target  = Encrypt_ID(str(target_uid))
        payload     = f"08a7c4839f1e10{enc_target}1801"
        enc_payload = encrypt_api(payload)
        headers     = {**FRIEND_HEADERS, "Authorization": f"Bearer {token}"}
        response    = requests.post(
            "https://clientbp.ggpolarbear.com/RequestAddingFriend",
            headers=headers,
            data=bytes.fromhex(enc_payload),
            verify=False,
            timeout=10
        )
        return response
    except:
        return None


def _update_friend_jwt():
    """Friend JWT token গুলো auto-refresh করে"""
    while True:
        with friend_accounts_lock:
            accounts = friend_accounts.copy()
        for uid, pwd in accounts:
            try:
                token = gJwt(uid, pwd)
                if token:
                    with friend_jwt_lock:
                        friend_jwt_tokens[uid] = token
            except:
                pass
        time.sleep(1)


def friend_request_worker(target_uid):
    _add_log(target_uid, "👤 [M4] Friend Request Spam started", "success")
    success = 0
    failed  = 0
    while active_spam_targets.get(target_uid, {}).get("running", False):
        with friend_accounts_lock:
            accounts = friend_accounts.copy()
        for uid, _ in accounts:
            if not active_spam_targets.get(target_uid, {}).get("running", False):
                break
            with friend_jwt_lock:
                token = friend_jwt_tokens.get(uid)
            if not token:
                failed += 1
                continue
            resp = _send_friend_request(target_uid, token)
            if resp and resp.status_code == 200:
                success += 1
                _inc_stat(target_uid, "friend")
                _add_log(target_uid, f"   👤 [{uid}] Friend req sent ✅", "success")
            else:
                failed += 1
            time.sleep(0.15)
        time.sleep(0.5)
    _add_log(target_uid, f"⏹️ [M4] Friend Spam stopped | ✅{success} ❌{failed}", "info")

# ============================================================
# COMBINED SPAM MASTER WORKER
# একটি UID দিলে চারটা method একসাথে thread এ চলে
# ============================================================
def start_combined_spam(target_uid, username, badges_str="all", fast_mode=False, duration_minutes=0):
    """
    চারটা spam একসাথে শুরু করে:
     - Thread 1: Badge Spam + Squad Invite  (account.txt)
     - Thread 2: Room Spam                  (room.txt connected clients)
     - Thread 3: Friend Request Spam        (friend.txt JWT)
    """
    with active_spam_lock:
        if target_uid in active_spam_targets and active_spam_targets[target_uid].get("running"):
            return False, "Already running for this UID"
        active_spam_targets[target_uid] = {
            "running":    True,
            "username":   username,
            "start_time": time.time(),
            "fast_mode":  fast_mode,
            "badges":     badges_str,
            "stats": {
                "badge":  0,
                "squad":  0,
                "room":   0,
                "friend": 0,
                "total":  0,
            },
            "logs": [],
        }

    if username not in user_activities:
        user_activities[username] = {"targets": [], "start_times": {}}
    if target_uid not in user_activities[username]["targets"]:
        user_activities[username]["targets"].append(target_uid)
    user_activities[username]["start_times"][target_uid] = time.time()

    # Thread 1: Badge + Squad
    threading.Thread(
        target=badge_squad_worker,
        args=(target_uid, badges_str, fast_mode),
        daemon=True
    ).start()

    # Thread 2: Room Spam
    threading.Thread(
        target=room_spam_worker,
        args=(target_uid,),
        daemon=True
    ).start()

    # Thread 3: Friend Request
    threading.Thread(
        target=friend_request_worker,
        args=(target_uid,),
        daemon=True
    ).start()

    # Auto-stop thread (duration > 0 হলে)
    if duration_minutes > 0:
        def auto_stop():
            time.sleep(duration_minutes * 60)
            stop_combined_spam(target_uid)
        threading.Thread(target=auto_stop, daemon=True).start()

    return True, f"Combined spam started for UID {target_uid}"


def stop_combined_spam(target_uid):
    with active_spam_lock:
        if target_uid in active_spam_targets:
            active_spam_targets[target_uid]["running"] = False
            username = active_spam_targets[target_uid].get("username")
            if username and username in user_activities:
                try:
                    user_activities[username]["targets"].remove(target_uid)
                except ValueError:
                    pass
            return True
    return False

# ============================================================
# PERSISTENT ROOM CLIENTS STARTUP
# ============================================================
def start_room_clients():
    for uid, pwd in load_room_accounts():
        time.sleep(3)
        FF_Client(uid, pwd)

# ============================================================
# FLASK ROUTES — USER
# ============================================================
@app.route('/')
def login_page():
    return render_template_string(LOGIN_HTML)

@app.route('/pending')
def pending_page():
    return render_template_string(PENDING_HTML)

@app.route('/dashboard')
@require_login
def dashboard_page():
    return render_template_string(DASHBOARD_HTML)

@app.route('/api/login', methods=['POST'])
def api_login():
    data     = request.get_json()
    username = data.get('username', '').strip()
    password = data.get('password', '').strip()
    if username in users_db and users_db[username].get('password') == password:
        if not users_db[username].get('approved', False):
            return jsonify({'success': False, 'pending': True, 'message': 'Account pending approval'})
        session['user'] = username
        return jsonify({'success': True})
    return jsonify({'success': False, 'message': 'Invalid username or password'})

@app.route('/api/register', methods=['POST'])
def api_register():
    data     = request.get_json()
    username = data.get('username', '').strip()
    password = data.get('password', '').strip()
    if not username or not password:
        return jsonify({'success': False, 'message': 'All fields required'})
    if username in users_db:
        return jsonify({'success': False, 'message': 'Username already exists'})
    users_db[username] = {
        'password': password,
        'approved': False,
        'created_at': datetime.now().strftime('%Y-%m-%d %H:%M')
    }
    save_users()
    return jsonify({'success': True, 'message': 'Registered! Waiting for admin approval.'})

@app.route('/api/logout', methods=['POST'])
def api_logout():
    session.pop('user', None)
    return jsonify({'success': True})

@app.route('/api/spam/start', methods=['POST'])
@require_login
def api_spam_start():
    data         = request.get_json()
    target_uid   = str(data.get('target_uid', '')).strip()
    badges_str   = data.get('badges', 'all')
    fast_mode    = data.get('fast_mode', False)
    duration_min = int(data.get('duration', 0))
    username     = session['user']

    if not target_uid or not target_uid.isdigit():
        return jsonify({'success': False, 'message': 'Invalid UID'})

    ok, msg = start_combined_spam(target_uid, username, badges_str, fast_mode, duration_min)
    return jsonify({'success': ok, 'message': msg})

@app.route('/api/spam/stop', methods=['POST'])
@require_login
def api_spam_stop():
    data       = request.get_json()
    target_uid = str(data.get('target_uid', '')).strip()
    ok         = stop_combined_spam(target_uid)
    return jsonify({'success': ok, 'message': 'Stopped' if ok else 'Not running'})

@app.route('/api/status')
@require_login
def api_status():
    username = session['user']
    with active_spam_lock:
        targets = []
        for uid, info in active_spam_targets.items():
            if not info.get("running"):
                continue
            elapsed = time.time() - info.get("start_time", time.time())
            targets.append({
                "uid":      uid,
                "stats":    info.get("stats", {}),
                "elapsed":  round(elapsed, 1),
                "logs":     info.get("logs", [])[-20:],
                "username": info.get("username"),
            })

    with connected_clients_lock:
        room_accounts = list(connected_clients.keys())

    with friend_accounts_lock:
        fa_list = [u for u, _ in friend_accounts]

    badge_accs = load_badge_accounts()

    return jsonify({
        "active_targets":     targets,
        "room_clients":       room_accounts,
        "friend_accounts":    fa_list,
        "badge_account_count": len(badge_accs),
        "xc4_available":      XC4_AVAILABLE,
    })

# ============================================================
# FLASK ROUTES — ADMIN
# ============================================================
@app.route('/admin')
def admin_login_page():
    return render_template_string(ADMIN_LOGIN_HTML)

@app.route('/api/admin/login', methods=['POST'])
def api_admin_login():
    data = request.get_json()
    if data.get('username') == ADMIN_USER and data.get('password') == ADMIN_PASS:
        session['admin'] = True
        return jsonify({'success': True})
    return jsonify({'success': False, 'message': 'Invalid admin credentials'})

@app.route('/admin/dashboard')
@require_admin
def admin_dashboard():
    with active_spam_lock:
        active_spam = [uid for uid, info in active_spam_targets.items() if info.get("running")]
    return render_template_string(ADMIN_DASH_HTML,
        users=users_db,
        activities=user_activities,
        active_spam=active_spam
    )

@app.route('/api/admin/approve', methods=['POST'])
@require_admin
def api_admin_approve():
    username = request.get_json().get('username', '').strip()
    if username in users_db:
        users_db[username]['approved'] = True
        save_users()
        return jsonify({'success': True})
    return jsonify({'success': False, 'message': 'User not found'})

@app.route('/api/admin/reject', methods=['POST'])
@require_admin
def api_admin_reject():
    username = request.get_json().get('username', '').strip()
    if username in users_db:
        users_db[username]['approved'] = False
        save_users()
        return jsonify({'success': True})
    return jsonify({'success': False, 'message': 'User not found'})

@app.route('/api/admin/delete', methods=['POST'])
@require_admin
def api_admin_delete():
    username = request.get_json().get('username', '').strip()
    if username in users_db:
        users_db.pop(username)
        save_users()
        return jsonify({'success': True})
    return jsonify({'success': False, 'message': 'User not found'})

@app.route('/api/admin/change_password', methods=['POST'])
@require_admin
def api_admin_change_password():
    data     = request.get_json()
    username = data.get('username', '').strip()
    new_pass = data.get('new_password', '').strip()
    if username in users_db:
        users_db[username]['password'] = new_pass
        save_users()
        return jsonify({'success': True})
    return jsonify({'success': False, 'message': 'User not found'})

@app.route('/api/admin/stop_all', methods=['POST'])
@require_admin
def api_admin_stop_all():
    username = request.get_json().get('username', '').strip()
    stopped  = 0
    with active_spam_lock:
        for uid, info in active_spam_targets.items():
            if info.get("username") == username and info.get("running"):
                info["running"] = False
                stopped += 1
    if username in user_activities:
        user_activities[username] = {"targets": [], "start_times": {}}
    return jsonify({'success': True, 'stopped': stopped})

@app.route('/admin/logout')
def admin_logout():
    session.pop('admin', None)
    return redirect(url_for('admin_login_page'))

# ============================================================
# HTML TEMPLATES
# ============================================================

# ----- Shared CSS -----
SHARED_CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Orbitron:wght@600;800;900&family=Rajdhani:wght@500;600;700&family=Poppins:wght@400;500;600;700&display=swap');
*{margin:0;padding:0;box-sizing:border-box}
body{background:linear-gradient(135deg,#001a33 0%,#000d1a 50%,#00152e 100%);min-height:100vh;color:#fff;font-family:'Rajdhani',sans-serif;overflow-x:hidden}
body::before{content:'';position:fixed;top:0;left:0;right:0;bottom:0;background:radial-gradient(circle at 20% 80%,rgba(0,212,255,0.08) 0%,transparent 50%),radial-gradient(circle at 80% 20%,rgba(0,102,204,0.08) 0%,transparent 50%);pointer-events:none;z-index:0}
.glass{background:rgba(0,20,40,0.75);backdrop-filter:blur(20px);border:1px solid rgba(0,212,255,0.2);border-radius:20px}
.ocean-glow{box-shadow:0 0 30px rgba(0,212,255,0.25)}
.ocean-btn{background:linear-gradient(135deg,#00d4ff,#0066cc);color:#000;font-weight:700;border:none;border-radius:12px;cursor:pointer;font-family:'Orbitron',sans-serif;letter-spacing:1.5px;transition:all 0.3s;padding:10px 20px}
.ocean-btn:hover{transform:translateY(-2px);box-shadow:0 6px 25px rgba(0,212,255,0.5)}
.danger-btn{background:linear-gradient(135deg,#ff0055,#cc0044);color:#fff;font-weight:700;border:none;border-radius:12px;cursor:pointer;font-family:'Orbitron',sans-serif;padding:8px 16px;transition:all 0.3s}
.success-btn{background:linear-gradient(135deg,#00ff88,#00cc66);color:#000;font-weight:700;border:none;border-radius:12px;cursor:pointer;padding:8px 16px;transition:all 0.3s}
.inp{background:rgba(0,10,25,0.8);border:1px solid rgba(0,212,255,0.25);border-radius:12px;color:#fff;padding:12px 16px;width:100%;outline:none;font-family:'Poppins',sans-serif;font-size:0.95rem;transition:0.3s}
.inp:focus{border-color:#00d4ff;box-shadow:0 0 15px rgba(0,212,255,0.2)}
.inp::placeholder{color:rgba(0,212,255,0.35)}
.toast{position:fixed;bottom:24px;right:24px;z-index:9999;background:rgba(0,20,40,0.95);border:1px solid rgba(0,212,255,0.4);border-radius:14px;padding:14px 22px;font-family:'Poppins',sans-serif;font-size:0.9rem;min-width:240px;box-shadow:0 8px 32px rgba(0,0,0,0.5);opacity:0;transform:translateY(10px);transition:all 0.4s;pointer-events:none}
.toast.show{opacity:1;transform:translateY(0)}
.avatar-ring{width:80px;height:80px;border-radius:50%;padding:3px;background:linear-gradient(135deg,#00d4ff,#0066cc,#00f0ff);box-shadow:0 0 25px rgba(0,212,255,0.4)}
.avatar-ring img{width:100%;height:100%;border-radius:50%;object-fit:cover;border:3px solid #001a33}
.particle{position:absolute;width:3px;height:3px;background:rgba(0,212,255,0.4);border-radius:50%;animation:floatUp linear infinite}
@keyframes floatUp{0%{transform:translateY(100vh);opacity:0}10%{opacity:1}90%{opacity:1}100%{transform:translateY(-10vh);opacity:0}}
.music-btn{position:fixed;top:14px;right:14px;z-index:100;background:rgba(0,20,40,0.9);border:1px solid rgba(0,212,255,0.3);border-radius:25px;padding:7px 16px;cursor:pointer;display:flex;align-items:center;gap:6px;font-family:'Orbitron',sans-serif;font-size:0.72rem;color:#00d4ff;transition:all 0.3s;letter-spacing:1px}
.music-btn:hover{border-color:#00d4ff;box-shadow:0 0 15px rgba(0,212,255,0.3)}
.method-badge{display:inline-block;padding:3px 10px;border-radius:20px;font-size:0.75rem;font-weight:700;letter-spacing:1px}
.m1{background:rgba(255,165,0,0.2);border:1px solid rgba(255,165,0,0.5);color:#ffa500}
.m2{background:rgba(138,43,226,0.2);border:1px solid rgba(138,43,226,0.5);color:#c47aff}
.m3{background:rgba(0,200,83,0.2);border:1px solid rgba(0,200,83,0.5);color:#00c853}
.m4{background:rgba(0,212,255,0.2);border:1px solid rgba(0,212,255,0.5);color:#00d4ff}
</style>"""

MUSIC_JS = """
<audio id="bgm" loop><source src="{music}" type="audio/mp4"></audio>
<script>
const bgm=document.getElementById('bgm');bgm.volume=0.35;
let muted=false;
document.addEventListener('click',()=>{{if(!muted)bgm.play().catch(()=>{{}});}},{{once:true}});
function toggleMusic(){{muted=!muted;if(muted){{bgm.pause();document.getElementById('mBtn').style.borderColor='rgba(255,0,85,0.4)';document.getElementById('mLabel').textContent='OFF'}}else{{bgm.play();document.getElementById('mBtn').style.borderColor='rgba(0,212,255,0.3)';document.getElementById('mLabel').textContent='ON'}}}}
</script>""".format(music=MUSIC_FILE)

# ----- Login Page -----
LOGIN_HTML = """<!DOCTYPE html>
<html lang="en">
<head><meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1.0">
<title>BD ADMIN - PAID SPAM TOOLS</title>
<link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.5.0/css/all.min.css">
""" + SHARED_CSS + """
<style>
.wrap{position:relative;z-index:1;min-height:100vh;display:flex;flex-direction:column;align-items:center;justify-content:center;padding:20px}
.particles{position:fixed;top:0;left:0;width:100%;height:100%;pointer-events:none;z-index:0;overflow:hidden}
.links{display:flex;gap:12px;margin-bottom:28px}
.link-btn{background:rgba(0,212,255,0.08);border:1px solid rgba(0,212,255,0.3);color:#00d4ff;font-size:0.78rem;font-weight:700;letter-spacing:1.5px;padding:9px 18px;border-radius:25px;text-decoration:none;display:flex;align-items:center;gap:6px;font-family:'Orbitron',sans-serif;transition:0.3s}
.link-btn:hover{background:linear-gradient(135deg,#00d4ff,#0066cc);color:#000}
.tabs{display:flex;gap:0;border-radius:12px;overflow:hidden;border:1px solid rgba(0,212,255,0.2);margin-bottom:22px}
.tab{flex:1;padding:10px;text-align:center;cursor:pointer;font-family:'Orbitron',sans-serif;font-size:0.8rem;letter-spacing:1px;transition:0.3s;color:rgba(255,255,255,0.5)}
.tab.active{background:linear-gradient(135deg,#00d4ff,#0066cc);color:#000}
</style>
</head>
<body>
<div class="particles" id="particles"></div>
""" + MUSIC_JS.replace('id="bgm"', 'id="bgm"') + """
<div class="music-btn" id="mBtn" onclick="toggleMusic()">
  <i class="fa-solid fa-volume-high" style="font-size:11px"></i>
  <span id="mLabel">ON</span>
</div>

<div class="wrap">
  <h1 style="font-family:'Orbitron',sans-serif;font-size:2rem;font-weight:900;letter-spacing:4px;text-shadow:0 0 20px rgba(0,212,255,0.6);margin-bottom:6px">BD ADMIN</h1>
  <p style="font-family:'Orbitron',sans-serif;font-size:0.85rem;color:rgba(0,212,255,0.7);letter-spacing:5px;margin-bottom:22px">PAID SPAM TOOLS</p>

  <div class="links">
    <a href="https://t.me/BD_ADMIN_CODER_OFFICIAL" target="_blank" class="link-btn"><i class="fa-brands fa-telegram"></i> CHANNEL</a>
    <a href="https://t.me/BD_ADMIN_20" target="_blank" class="link-btn"><i class="fa-solid fa-phone"></i> OWNER</a>
  </div>

  <div class="glass ocean-glow" style="width:100%;max-width:400px;padding:30px">
    <div style="display:flex;justify-content:center;margin-bottom:20px">
      <div class="avatar-ring">
        <img src='""" + PROFILE_PIC + """' onerror="this.src='https://via.placeholder.com/80/001a33/00d4ff?text=BD'" alt="BD">
      </div>
    </div>

    <div class="tabs">
      <div class="tab active" id="tabLogin" onclick="switchTab('login')">LOGIN</div>
      <div class="tab" id="tabRegister" onclick="switchTab('register')">REGISTER</div>
    </div>

    <!-- Login Form -->
    <div id="loginForm">
      <div style="margin-bottom:14px"><input class="inp" id="lUser" placeholder="Username" autocomplete="off"></div>
      <div style="margin-bottom:18px"><input class="inp" id="lPass" placeholder="Password" type="password"></div>
      <button class="ocean-btn" style="width:100%;padding:13px;font-size:0.9rem" onclick="doLogin()">
        <i class="fa-solid fa-arrow-right-to-bracket"></i> LOGIN
      </button>
    </div>

    <!-- Register Form -->
    <div id="registerForm" style="display:none">
      <div style="margin-bottom:14px"><input class="inp" id="rUser" placeholder="Username" autocomplete="off"></div>
      <div style="margin-bottom:18px"><input class="inp" id="rPass" placeholder="Password" type="password"></div>
      <button class="ocean-btn" style="width:100%;padding:13px;font-size:0.9rem" onclick="doRegister()">
        <i class="fa-solid fa-user-plus"></i> REGISTER
      </button>
    </div>
  </div>

  <a href="/admin" style="color:rgba(0,212,255,0.4);font-size:0.72rem;font-family:'Orbitron',sans-serif;letter-spacing:2px;text-decoration:none;margin-top:18px;transition:0.3s" onmouseover="this.style.color='#00d4ff'" onmouseout="this.style.color='rgba(0,212,255,0.4)'">
    <i class="fa-solid fa-shield-halved"></i> ADMIN PANEL
  </a>
</div>

<div class="toast" id="toast"></div>

<script>
// Particles
const pc=document.getElementById('particles');
for(let i=0;i<25;i++){const p=document.createElement('div');p.className='particle';p.style.cssText=`left:${Math.random()*100}%;animation-duration:${Math.random()*8+4}s;animation-delay:${Math.random()*5}s;width:${Math.random()*3+1}px;height:${Math.random()*3+1}px`;pc.appendChild(p)}

function switchTab(t){
  document.getElementById('loginForm').style.display=t==='login'?'':'none';
  document.getElementById('registerForm').style.display=t==='register'?'':'none';
  document.getElementById('tabLogin').className='tab'+(t==='login'?' active':'');
  document.getElementById('tabRegister').className='tab'+(t==='register'?' active':'');
}

function toast(msg,err=false){
  const el=document.getElementById('toast');
  el.textContent=msg;
  el.style.borderColor=err?'rgba(255,0,85,0.5)':'rgba(0,212,255,0.5)';
  el.style.color=err?'#ff6080':'#00d4ff';
  el.classList.add('show');
  setTimeout(()=>el.classList.remove('show'),3500);
}

async function doLogin(){
  const u=document.getElementById('lUser').value.trim();
  const p=document.getElementById('lPass').value.trim();
  if(!u||!p)return toast('Enter credentials',true);
  const r=await fetch('/api/login',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({username:u,password:p})});
  const d=await r.json();
  if(d.success){window.location='/dashboard'}
  else if(d.pending){toast('Account pending admin approval ⏳')}
  else toast(d.message||'Login failed',true);
}

async function doRegister(){
  const u=document.getElementById('rUser').value.trim();
  const p=document.getElementById('rPass').value.trim();
  if(!u||!p)return toast('Fill all fields',true);
  const r=await fetch('/api/register',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({username:u,password:p})});
  const d=await r.json();
  if(d.success){toast('✅ Registered! Waiting for approval...');setTimeout(()=>switchTab('login'),1500)}
  else toast(d.message,true);
}

// Enter key
document.addEventListener('keydown',e=>{if(e.key==='Enter'){const lv=document.getElementById('loginForm').style.display;if(lv!=='none')doLogin();else doRegister()}});
</script>
</body>
</html>"""

# ----- Pending Approval Page -----
PENDING_HTML = """<!DOCTYPE html>
<html><head><meta charset="UTF-8"><title>Pending Approval</title>
<link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.5.0/css/all.min.css">
""" + SHARED_CSS + """
</head><body>
<div style="min-height:100vh;display:flex;align-items:center;justify-content:center;padding:20px">
  <div class="glass ocean-glow" style="max-width:400px;width:100%;padding:40px;text-align:center">
    <i class="fa-solid fa-clock" style="font-size:3rem;color:#00d4ff;margin-bottom:20px;display:block"></i>
    <h2 style="font-family:'Orbitron',sans-serif;color:#00d4ff;margin-bottom:12px">PENDING APPROVAL</h2>
    <p style="color:rgba(255,255,255,0.6);margin-bottom:24px;line-height:1.6">Your account is waiting for admin approval. Contact the owner on Telegram.</p>
    <a href="https://t.me/BD_ADMIN_20" target="_blank" style="display:inline-block;background:linear-gradient(135deg,#00d4ff,#0066cc);color:#000;padding:10px 24px;border-radius:12px;font-family:'Orbitron',sans-serif;font-weight:700;text-decoration:none;font-size:0.85rem;letter-spacing:1px">
      <i class="fa-brands fa-telegram"></i> CONTACT OWNER
    </a>
    <br><br>
    <a href="/" style="color:rgba(0,212,255,0.5);font-size:0.8rem;font-family:'Orbitron',sans-serif;text-decoration:none">← Back to Login</a>
  </div>
</div>
</body></html>"""

# ----- Main Dashboard -----
DASHBOARD_HTML = """<!DOCTYPE html>
<html lang="en">
<head><meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1.0">
<title>BD ADMIN - Dashboard</title>
<link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.5.0/css/all.min.css">
""" + SHARED_CSS + """
<style>
.container{position:relative;z-index:1;max-width:1200px;margin:0 auto;padding:20px}
.header{text-align:center;padding:30px 0 20px}
.header h1{font-family:'Orbitron',sans-serif;font-size:1.8rem;font-weight:900;letter-spacing:4px;text-shadow:0 0 20px rgba(0,212,255,0.5);margin-bottom:6px}
.stat-box{background:rgba(0,10,25,0.6);border:1px solid rgba(0,212,255,0.15);border-radius:14px;padding:16px;text-align:center}
.stat-num{font-family:'Orbitron',sans-serif;font-size:2rem;font-weight:900;margin-top:6px}
.badge-chip{padding:5px 12px;border-radius:20px;cursor:pointer;font-size:0.82rem;font-weight:700;letter-spacing:1px;transition:0.3s;background:rgba(255,255,255,0.05);border:1px solid rgba(255,255,255,0.15);color:rgba(255,255,255,0.6)}
.badge-chip.on{background:rgba(0,212,255,0.2);border-color:#00d4ff;color:#00d4ff;box-shadow:0 0 10px rgba(0,212,255,0.25)}
.log-line{padding:3px 0;font-family:'Courier New',monospace;font-size:0.78rem;border-bottom:1px solid rgba(255,255,255,0.03)}
.log-success{color:#00ff88}.log-error{color:#ff4466}.log-info{color:#00d4ff}
.target-card{background:rgba(0,10,25,0.8);border:2px solid rgba(0,212,255,0.3);border-radius:16px;padding:16px;position:relative}
.target-banner{width:100%;border-radius:10px;border:1px solid rgba(0,212,255,0.2);min-height:80px;object-fit:cover;background:rgba(0,0,0,0.4)}
.progress-ring{display:flex;gap:6px;flex-wrap:wrap;margin-top:8px}
.method-stat{flex:1;min-width:80px;background:rgba(0,0,0,0.3);border-radius:10px;padding:8px;text-align:center}
.method-stat .num{font-family:'Orbitron',sans-serif;font-size:1.2rem;font-weight:900}
</style>
</head>
<body>
""" + MUSIC_JS + """
<div class="music-btn" id="mBtn" onclick="toggleMusic()">
  <i class="fa-solid fa-volume-high" style="font-size:11px"></i>
  <span id="mLabel">ON</span>
</div>

<div class="container">
  <!-- Header -->
  <div class="header">
    <h1>⚡ BD ADMIN <span style="color:#00d4ff">COMBINED SPAM</span></h1>
    <p style="font-family:'Orbitron',sans-serif;font-size:0.75rem;color:rgba(0,212,255,0.6);letter-spacing:4px">ALL 4 METHODS — ONE UID</p>
    <div style="margin-top:14px;display:flex;align-items:center;justify-content:center;gap:16px;flex-wrap:wrap">
      <span class="method-badge m1">M1 Badge</span>
      <span class="method-badge m2">M2 Squad Invite</span>
      <span class="method-badge m3">M3 Room Spam</span>
      <span class="method-badge m4">M4 Friend Req</span>
      <span id="userLabel" style="color:rgba(0,212,255,0.6);font-size:0.82rem;font-family:'Orbitron',sans-serif"></span>
      <button onclick="doLogout()" style="background:none;border:1px solid rgba(255,0,85,0.3);color:#ff4466;border-radius:8px;padding:4px 14px;cursor:pointer;font-size:0.78rem;font-family:'Orbitron',sans-serif">LOGOUT</button>
    </div>
  </div>

  <!-- Stats Row -->
  <div style="display:grid;grid-template-columns:repeat(4,1fr);gap:14px;margin-bottom:24px">
    <div class="stat-box">
      <div style="color:rgba(255,255,255,0.5);font-size:0.8rem">Active Targets</div>
      <div class="stat-num" id="sTargets" style="color:#00d4ff">0</div>
    </div>
    <div class="stat-box">
      <div style="color:rgba(255,255,255,0.5);font-size:0.8rem">Room Clients</div>
      <div class="stat-num" id="sRoom" style="color:#00c853">0</div>
    </div>
    <div class="stat-box">
      <div style="color:rgba(255,255,255,0.5);font-size:0.8rem">Badge Accs</div>
      <div class="stat-num" id="sBadge" style="color:#ffa500">0</div>
    </div>
    <div class="stat-box">
      <div style="color:rgba(255,255,255,0.5);font-size:0.8rem">Friend Accs</div>
      <div class="stat-num" id="sFriend" style="color:#c47aff">0</div>
    </div>
  </div>

  <!-- Control Panel -->
  <div class="glass" style="padding:24px;margin-bottom:24px">
    <h2 style="font-family:'Orbitron',sans-serif;font-size:1rem;color:#00d4ff;margin-bottom:18px;letter-spacing:2px">
      <i class="fa-solid fa-rocket"></i> LAUNCH COMBINED SPAM
    </h2>
    <div style="display:grid;grid-template-columns:1fr auto;gap:14px;align-items:end;flex-wrap:wrap">
      <div>
        <label style="font-size:0.8rem;color:rgba(255,255,255,0.5);font-family:'Orbitron',sans-serif;letter-spacing:1px;display:block;margin-bottom:6px">TARGET UID</label>
        <div style="display:flex;gap:10px">
          <input class="inp" id="targetUid" placeholder="Enter Free Fire UID" style="flex:1" oninput="this.value=this.value.replace(/\\D/g,'')">
          <button class="ocean-btn" style="padding:12px 16px;font-size:0.8rem" onclick="pasteUid()" title="Paste UID">
            <i class="fa-solid fa-paste"></i>
          </button>
        </div>
      </div>
      <div>
        <label style="font-size:0.8rem;color:rgba(255,255,255,0.5);font-family:'Orbitron',sans-serif;letter-spacing:1px;display:block;margin-bottom:6px">DURATION (MIN)</label>
        <input class="inp" id="duration" placeholder="0 = unlimited" type="number" min="0" style="width:130px">
      </div>
    </div>

    <!-- Badge Selector -->
    <div style="margin-top:16px">
      <label style="font-size:0.8rem;color:rgba(255,255,255,0.5);font-family:'Orbitron',sans-serif;letter-spacing:1px;display:block;margin-bottom:8px">BADGES (M1)</label>
      <div style="display:flex;gap:8px;flex-wrap:wrap" id="badgeChips">
        <div class="badge-chip on" data-v="all">All Badges</div>
        <div class="badge-chip" data-v="s1">🔴 Craftland</div>
        <div class="badge-chip" data-v="s2">🟣 V-Badge</div>
        <div class="badge-chip" data-v="s3">🟢 Moderator</div>
        <div class="badge-chip" data-v="s4">🔵 Small V</div>
        <div class="badge-chip" data-v="s5">🟡 Pro Badge</div>
      </div>
    </div>

    <!-- Options -->
    <div style="display:flex;gap:24px;align-items:center;margin-top:16px;flex-wrap:wrap">
      <label style="display:flex;align-items:center;gap:8px;cursor:pointer;font-size:0.88rem">
        <input type="checkbox" id="fastMode" style="width:18px;height:18px;accent-color:#00d4ff"> Fast Mode
      </label>
      <div style="display:flex;gap:10px;margin-left:auto">
        <button class="ocean-btn" style="font-size:0.85rem;padding:12px 22px" onclick="startSpam()">
          <i class="fa-solid fa-play"></i> START ALL 4
        </button>
      </div>
    </div>

    <div id="spamMsg" style="margin-top:12px;font-size:0.85rem;opacity:0;transition:0.4s;font-family:'Poppins',sans-serif"></div>
  </div>

  <!-- Active Targets -->
  <div class="glass" style="padding:24px;margin-bottom:24px">
    <h2 style="font-family:'Orbitron',sans-serif;font-size:1rem;color:#ff4466;margin-bottom:16px;letter-spacing:2px">
      <i class="fa-solid fa-crosshairs"></i> ACTIVE SESSIONS
    </h2>
    <div id="activeTargets" style="display:grid;grid-template-columns:repeat(auto-fill,minmax(280px,1fr));gap:16px">
      <p style="color:rgba(255,255,255,0.3);font-size:0.85rem">No active sessions...</p>
    </div>
  </div>

  <!-- Logs -->
  <div class="glass" style="padding:24px;margin-bottom:24px">
    <h2 style="font-family:'Orbitron',sans-serif;font-size:1rem;color:#00d4ff;margin-bottom:14px;letter-spacing:2px">
      <i class="fa-solid fa-terminal"></i> REAL-TIME LOGS
    </h2>
    <div id="logBox" style="background:#000;border:1px solid rgba(255,255,255,0.08);border-radius:10px;padding:14px;height:200px;overflow-y:auto"></div>
  </div>
</div>

<div class="toast" id="toastEl"></div>

<script>
let selectedBadges=['all'];

// Badge chip toggle
document.getElementById('badgeChips').addEventListener('click',function(e){
  const chip=e.target.closest('.badge-chip');
  if(!chip)return;
  const v=chip.dataset.v;
  if(v==='all'){
    document.querySelectorAll('.badge-chip').forEach(c=>c.classList.remove('on'));
    chip.classList.add('on');
    selectedBadges=['all'];
  }else{
    document.querySelector('.badge-chip[data-v="all"]').classList.remove('on');
    chip.classList.toggle('on');
    selectedBadges=Array.from(document.querySelectorAll('.badge-chip.on')).map(c=>c.dataset.v);
    if(selectedBadges.length===0){
      document.querySelector('.badge-chip[data-v="all"]').classList.add('on');
      selectedBadges=['all'];
    }
  }
});

function toast(msg,err=false){
  const el=document.getElementById('toastEl');
  el.textContent=msg;
  el.style.borderColor=err?'rgba(255,0,85,0.5)':'rgba(0,212,255,0.5)';
  el.style.color=err?'#ff6080':'#00d4ff';
  el.classList.add('show');
  setTimeout(()=>el.classList.remove('show'),3500);
}

async function pasteUid(){
  try{const t=await navigator.clipboard.readText();if(/^\\d+$/.test(t.trim())){document.getElementById('targetUid').value=t.trim();toast('UID pasted ✅')}}catch(e){toast('Clipboard denied',true)}
}

async function startSpam(){
  const uid=document.getElementById('targetUid').value.trim();
  const fast=document.getElementById('fastMode').checked;
  const dur=parseInt(document.getElementById('duration').value)||0;
  if(!uid)return toast('Enter target UID',true);
  const msg=document.getElementById('spamMsg');
  msg.style.opacity=1;msg.style.color='#00d4ff';msg.textContent='Starting...';
  const r=await fetch('/api/spam/start',{method:'POST',headers:{'Content-Type':'application/json'},
    body:JSON.stringify({target_uid:uid,badges:selectedBadges.join(','),fast_mode:fast,duration:dur})});
  const d=await r.json();
  msg.style.color=d.success?'#00ff88':'#ff4466';
  msg.textContent=d.message;
  if(d.success){document.getElementById('targetUid').value='';fetchStatus()}
  setTimeout(()=>{msg.style.opacity=0},4000);
}

async function stopSpam(uid){
  const r=await fetch('/api/spam/stop',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({target_uid:uid})});
  const d=await r.json();
  toast(d.success?'Stopped ✅':'Stop failed',!d.success);
  fetchStatus();
}

async function doLogout(){
  await fetch('/api/logout',{method:'POST'});
  window.location='/';
}

function buildTargetCard(t){
  const s=t.stats||{};
  return `<div class="target-card">
    <img class="target-banner" src="https://nirob-free-fire-baner.vercel.app/profile?uid=${t.uid}" 
         onerror="this.src='https://via.placeholder.com/300x90/000d1a/00d4ff?text=UID+${t.uid}'" alt="Banner">
    <div style="margin-top:10px;display:flex;justify-content:space-between;align-items:center">
      <div>
        <div style="font-family:'Orbitron',sans-serif;color:#00d4ff;font-size:0.9rem">${t.uid}</div>
        <div style="font-size:0.75rem;color:rgba(255,255,255,0.4)">${t.elapsed}s elapsed</div>
      </div>
      <button class="danger-btn" style="font-size:0.75rem;padding:6px 12px" onclick="stopSpam('${t.uid}')">⏹ STOP</button>
    </div>
    <div class="progress-ring">
      <div class="method-stat"><div style="font-size:0.65rem;color:#ffa500">BADGE</div><div class="num" style="color:#ffa500">${s.badge||0}</div></div>
      <div class="method-stat"><div style="font-size:0.65rem;color:#c47aff">SQUAD</div><div class="num" style="color:#c47aff">${s.squad||0}</div></div>
      <div class="method-stat"><div style="font-size:0.65rem;color:#00c853">ROOM</div><div class="num" style="color:#00c853">${s.room||0}</div></div>
      <div class="method-stat"><div style="font-size:0.65rem;color:#00d4ff">FRIEND</div><div class="num" style="color:#00d4ff">${s.friend||0}</div></div>
    </div>
  </div>`;
}

async function fetchStatus(){
  try{
    const r=await fetch('/api/status');
    const d=await r.json();

    document.getElementById('sTargets').textContent=d.active_targets.length;
    document.getElementById('sRoom').textContent=d.room_clients.length;
    document.getElementById('sBadge').textContent=d.badge_account_count;
    document.getElementById('sFriend').textContent=d.friend_accounts.length;

    const tDiv=document.getElementById('activeTargets');
    if(d.active_targets.length===0){
      tDiv.innerHTML='<p style="color:rgba(255,255,255,0.3);font-size:0.85rem">No active sessions...</p>';
    }else{
      tDiv.innerHTML=d.active_targets.map(buildTargetCard).join('');
    }

    // Logs: combine all targets
    const logBox=document.getElementById('logBox');
    let allLogs=[];
    d.active_targets.forEach(t=>{(t.logs||[]).forEach(l=>allLogs.push({...l,uid:t.uid}))});
    allLogs.sort((a,b)=>a.ts.localeCompare(b.ts));
    logBox.innerHTML=allLogs.slice(-60).map(l=>{
      const cls=l.level==='success'?'log-success':l.level==='error'?'log-error':'log-info';
      return `<div class="log-line ${cls}">[${l.ts}][${l.uid}] ${l.msg}</div>`;
    }).join('');
    logBox.scrollTop=logBox.scrollHeight;
  }catch(e){}
}

setInterval(fetchStatus,3000);
fetchStatus();
</script>
</body>
</html>"""

# ----- Admin Login -----
ADMIN_LOGIN_HTML = """<!DOCTYPE html>
<html><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1.0">
<title>Admin Login</title>
<link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.5.0/css/all.min.css">
""" + SHARED_CSS + """
</head><body>
<div style="min-height:100vh;display:flex;align-items:center;justify-content:center;padding:20px">
  <div class="glass ocean-glow" style="width:100%;max-width:380px;padding:36px">
    <div style="text-align:center;margin-bottom:24px">
      <i class="fa-solid fa-shield-halved" style="font-size:2.5rem;color:#00d4ff;margin-bottom:10px;display:block"></i>
      <h2 style="font-family:'Orbitron',sans-serif;font-size:1.2rem;color:#00d4ff;letter-spacing:3px">ADMIN PANEL</h2>
    </div>
    <div style="margin-bottom:14px"><input class="inp" id="aUser" placeholder="Admin Username"></div>
    <div style="margin-bottom:20px"><input class="inp" id="aPass" placeholder="Admin Password" type="password"></div>
    <button class="ocean-btn" style="width:100%;padding:13px;font-size:0.9rem" onclick="adminLogin()">
      <i class="fa-solid fa-lock"></i> ACCESS ADMIN
    </button>
    <div style="text-align:center;margin-top:16px">
      <a href="/" style="color:rgba(0,212,255,0.4);font-size:0.78rem;font-family:'Orbitron',sans-serif;text-decoration:none">← Back</a>
    </div>
  </div>
</div>
<div class="toast" id="toast"></div>
<script>
function toast(msg,err=false){const el=document.getElementById('toast');el.textContent=msg;el.style.color=err?'#ff6080':'#00d4ff';el.classList.add('show');setTimeout(()=>el.classList.remove('show'),3000)}
async function adminLogin(){
  const u=document.getElementById('aUser').value.trim();
  const p=document.getElementById('aPass').value.trim();
  if(!u||!p)return toast('Fill all fields',true);
  const r=await fetch('/api/admin/login',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({username:u,password:p})});
  const d=await r.json();
  if(d.success)window.location='/admin/dashboard';
  else toast(d.message||'Access denied',true);
}
document.addEventListener('keydown',e=>{if(e.key==='Enter')adminLogin()});
</script>
</body></html>"""

# ----- Admin Dashboard -----
ADMIN_DASH_HTML = """<!DOCTYPE html>
<html><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1.0">
<title>Admin Dashboard</title>
<link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.5.0/css/all.min.css">
""" + SHARED_CSS + """
<style>
.container{position:relative;z-index:1;max-width:1100px;margin:0 auto;padding:20px}
.user-card{background:rgba(0,10,25,0.7);border:1px solid rgba(0,212,255,0.15);border-radius:14px;padding:16px;display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;margin-bottom:10px}
.status-approved{background:rgba(0,255,136,0.15);border:1px solid rgba(0,255,136,0.4);color:#00ff88;padding:3px 10px;border-radius:20px;font-size:0.72rem;font-family:'Orbitron',sans-serif;font-weight:700;letter-spacing:1px}
.status-pending{background:rgba(255,165,0,0.15);border:1px solid rgba(255,165,0,0.4);color:#ffa500;padding:3px 10px;border-radius:20px;font-size:0.72rem;font-family:'Orbitron',sans-serif;font-weight:700;letter-spacing:1px}
.modal-overlay{display:none;position:fixed;inset:0;background:rgba(0,0,0,0.7);backdrop-filter:blur(8px);z-index:1000;align-items:center;justify-content:center}
.modal-overlay.show{display:flex}
.modal{background:#001428;border:1px solid rgba(0,212,255,0.3);border-radius:20px;padding:28px;width:100%;max-width:380px}
</style>
</head><body>
<div class="container">
  <div style="display:flex;align-items:center;justify-content:space-between;padding:20px 0;border-bottom:1px solid rgba(0,212,255,0.1);margin-bottom:24px;flex-wrap:wrap;gap:12px">
    <div>
      <h1 style="font-family:'Orbitron',sans-serif;font-size:1.3rem;color:#00d4ff;letter-spacing:3px">
        <i class="fa-solid fa-shield-halved"></i> ADMIN DASHBOARD
      </h1>
      <p style="font-size:0.75rem;color:rgba(255,255,255,0.4);margin-top:4px">BD ADMIN SPAM TOOLS</p>
    </div>
    <a href="/admin/logout" style="background:rgba(255,0,85,0.15);border:1px solid rgba(255,0,85,0.3);color:#ff4466;padding:8px 18px;border-radius:10px;font-family:'Orbitron',sans-serif;font-size:0.75rem;text-decoration:none;letter-spacing:1px">LOGOUT</a>
  </div>

  <!-- Active Spam Monitor -->
  <div class="glass" style="padding:20px;margin-bottom:20px">
    <h2 style="font-family:'Orbitron',sans-serif;font-size:0.95rem;color:#ff4466;margin-bottom:14px;letter-spacing:2px">
      <i class="fa-solid fa-satellite-dish"></i> ACTIVE SPAM MONITOR
    </h2>
    {% if active_spam %}
    <div style="display:flex;flex-wrap:wrap;gap:10px">
      {% for target in active_spam %}
      <div style="background:rgba(255,0,85,0.1);border:1px solid rgba(255,0,85,0.25);border-radius:10px;padding:10px 16px;text-align:center">
        <div style="font-size:0.65rem;color:rgba(255,255,255,0.4)">TARGET</div>
        <div style="font-family:'Orbitron',sans-serif;color:#ff4466;font-size:0.9rem;font-weight:900">{{ target }}</div>
        <div style="font-size:0.6rem;color:rgba(255,255,255,0.3);margin-top:2px">Running</div>
      </div>
      {% endfor %}
    </div>
    {% else %}
    <p style="color:rgba(255,255,255,0.3);font-size:0.85rem">No active spam operations</p>
    {% endif %}
  </div>

  <!-- User Management -->
  <div class="glass" style="padding:20px;margin-bottom:20px">
    <h2 style="font-family:'Orbitron',sans-serif;font-size:0.95rem;color:#00d4ff;margin-bottom:16px;letter-spacing:2px">
      <i class="fa-solid fa-users"></i> USER MANAGEMENT
    </h2>
    {% for username, user_data in users.items() %}
    <div class="user-card" id="user-card-{{ username }}">
      <div style="display:flex;align-items:center;gap:12px">
        <div style="width:36px;height:36px;border-radius:50%;background:rgba(0,212,255,0.1);border:1px solid rgba(0,212,255,0.3);display:flex;align-items:center;justify-content:center">
          <i class="fa-solid fa-user" style="color:#00d4ff;font-size:0.85rem"></i>
        </div>
        <div>
          <div style="font-weight:700;font-size:0.9rem">{{ username }}</div>
          <div style="font-size:0.72rem;color:rgba(255,255,255,0.4)">{{ user_data.get('created_at','N/A') }}</div>
        </div>
      </div>
      <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">
        <span class="status-{{ 'approved' if user_data.get('approved') else 'pending' }}">
          {{ 'APPROVED' if user_data.get('approved') else 'PENDING' }}
        </span>
        {% if not user_data.get('approved') %}
        <button onclick="approveUser('{{ username }}')" class="success-btn" style="font-size:0.72rem;padding:5px 12px">
          <i class="fa-solid fa-check"></i> APPROVE
        </button>
        {% else %}
        <button onclick="rejectUser('{{ username }}')" class="ocean-btn" style="font-size:0.72rem;padding:5px 12px;background:linear-gradient(135deg,#ffa500,#cc7700);color:#000">
          <i class="fa-solid fa-ban"></i> REJECT
        </button>
        {% endif %}
        {% if username in activities and activities[username].get('targets') %}
        <button onclick="stopAll('{{ username }}')" class="danger-btn" style="font-size:0.72rem;padding:5px 12px">
          <i class="fa-solid fa-stop"></i> STOP SPAM
        </button>
        {% endif %}
        <button onclick="showPassModal('{{ username }}')" class="ocean-btn" style="font-size:0.72rem;padding:5px 12px">
          <i class="fa-solid fa-key"></i> PASS
        </button>
        <button onclick="deleteUser('{{ username }}')" class="danger-btn" style="font-size:0.72rem;padding:5px 12px">
          <i class="fa-solid fa-trash"></i>
        </button>
      </div>
      {% if username in activities and activities[username].get('targets') %}
      <div style="width:100%;background:rgba(255,0,85,0.07);border:1px solid rgba(255,0,85,0.15);border-radius:8px;padding:8px;margin-top:4px">
        <span style="font-size:0.72rem;color:#ff4466;font-family:'Orbitron',sans-serif">ACTIVE TARGETS: </span>
        {% for t in activities[username]['targets'] %}
        <span style="background:rgba(255,0,85,0.15);border:1px solid rgba(255,0,85,0.3);color:#ff4466;font-size:0.72rem;padding:2px 8px;border-radius:12px;font-family:monospace">{{ t }}</span>
        {% endfor %}
      </div>
      {% endif %}
    </div>
    {% else %}
    <p style="color:rgba(255,255,255,0.3);text-align:center;padding:20px">No users registered yet</p>
    {% endfor %}
  </div>
</div>

<!-- Password Modal -->
<div class="modal-overlay" id="passModal">
  <div class="modal">
    <h3 style="font-family:'Orbitron',sans-serif;color:#00d4ff;margin-bottom:6px">Change Password</h3>
    <p style="font-size:0.82rem;color:rgba(255,255,255,0.5);margin-bottom:16px">User: <span id="modalUser" style="color:#00d4ff;font-weight:700"></span></p>
    <input class="inp" id="newPass" type="password" placeholder="New password" style="margin-bottom:16px">
    <div style="display:flex;gap:10px">
      <button onclick="closeModal()" style="flex:1;padding:10px;border-radius:10px;background:rgba(255,255,255,0.05);border:1px solid rgba(255,255,255,0.1);color:#fff;cursor:pointer;font-family:'Orbitron',sans-serif;font-size:0.8rem">CANCEL</button>
      <button onclick="changePass()" class="ocean-btn" style="flex:1;padding:10px;font-size:0.8rem">UPDATE</button>
    </div>
  </div>
</div>

<div class="toast" id="toast"></div>

<script>
let modalUser='';
function toast(msg,err=false){const el=document.getElementById('toast');el.textContent=msg;el.style.color=err?'#ff6080':'#00d4ff';el.classList.add('show');setTimeout(()=>el.classList.remove('show'),3000)}
async function approveUser(u){const r=await fetch('/api/admin/approve',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({username:u})});const d=await r.json();if(d.success){toast('✅ '+u+' approved');setTimeout(()=>location.reload(),800)}else toast(d.message,true)}
async function rejectUser(u){const r=await fetch('/api/admin/reject',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({username:u})});const d=await r.json();if(d.success){toast(u+' rejected');setTimeout(()=>location.reload(),800)}else toast(d.message,true)}
async function deleteUser(u){if(!confirm('Delete '+u+'?'))return;const r=await fetch('/api/admin/delete',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({username:u})});const d=await r.json();if(d.success){toast('Deleted');document.getElementById('user-card-'+u).remove()}else toast(d.message,true)}
async function stopAll(u){if(!confirm('Stop all spam for '+u+'?'))return;const r=await fetch('/api/admin/stop_all',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({username:u})});const d=await r.json();toast(d.success?'Stopped '+d.stopped+' sessions':'Failed',!d.success)}
function showPassModal(u){modalUser=u;document.getElementById('modalUser').textContent=u;document.getElementById('passModal').classList.add('show')}
function closeModal(){document.getElementById('passModal').classList.remove('show');document.getElementById('newPass').value='';modalUser=''}
async function changePass(){const p=document.getElementById('newPass').value.trim();if(!p)return toast('Enter password',true);const r=await fetch('/api/admin/change_password',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({username:modalUser,new_password:p})});const d=await r.json();if(d.success){toast('✅ Password changed');closeModal()}else toast(d.message,true)}
</script>
</body></html>"""

# ============================================================
# MAIN ENTRY
# ============================================================
if __name__ == '__main__':
    print("\n" + "=" * 60)
    print("🔥 BD ADMIN COMBINED SPAM TOOL — ALL 4 METHODS")
    print("   M1: All Badge Spam     (account.txt)")
    print("   M2: Squad/Group Invite (account.txt + xC4)")
    print("   M3: Room Spam          (room.txt)")
    print("   M4: Friend Request     (friend.txt)")
    print(f"   xC4: {'✅ Available' if XC4_AVAILABLE else '❌ Not found'}")
    print("=" * 60)

    # Load friend accounts + start JWT refresh
    friend_accounts = Load_Friend_Accounts()
    if friend_accounts:
        print(f"[+] Loaded {len(friend_accounts)} friend accounts")
        threading.Thread(target=_update_friend_jwt, daemon=True).start()
    else:
        print("[!] No friend accounts (friend.txt)")

    # Start persistent room spam clients
    room_accs = load_room_accounts()
    if room_accs:
        print(f"[+] Starting {len(room_accs)} room clients...")
        threading.Thread(target=start_room_clients, daemon=True).start()
    else:
        print("[!] No room accounts (room.txt)")

    badge_accs = load_badge_accounts()
    print(f"[+] Badge/Squad accounts: {len(badge_accs)} (account.txt)")
    print("=" * 60 + "\n")

    port = int(os.environ.get("PORT", 5000))
    app.run(host='0.0.0.0', port=port, debug=False, use_reloader=False)
