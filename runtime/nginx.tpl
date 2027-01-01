# WAVE | nginx in front of Marzban + Xray (rendered by start.sh on every start, placeholders = double-underscore NAMES)
# What a visitor sees: an ordinary public website. Everything else answers only
# to its real clients:
#   - config paths look like the API / static endpoints of a web app and answer only to real WebSocket / XHTTP clients
#   - the panel lives on a secret path; visiting it sets a cookie, and without that cookie the panel's API,
#     assets and helper services answer with the website's own 404 page (a scanner learns nothing)
# the panel gate map concatenates cookie + header values; give it room (nginx default 64 is too small)
map_hash_bucket_size 128;
map_hash_max_size 512;
# 🔕 the access log is the one place the secret paths could quietly leak: a proxy
# log, a platform log drain, a support bundle. The log keeps the method, the
# status, the size and the address — everything an operator needs to see that the
# site is healthy — and replaces the path of the console, the subscription and
# every config with a placeholder. A request to an ordinary page is logged as
# itself.
map $uri $wave_log_path {
    default                          $uri;   # $uri, not $request_uri: a secret path in the query must not be logged
    "~^__PANEL__"                    "/[console]";
    "~^/__SUB__/"                    "/[subscription]";
    "~^__P_CORE__"                   "/[realtime]";
    "~^__P_V__"                      "/[realtime]";
    "~^__P_M__"                      "/[realtime]";
    "~^__P_T__"                      "/[realtime]";
    "~^__P_U__"                      "/[realtime]";
    "~^__P_X__"                      "/[realtime]";
    "~^__P_S__"                      "/[realtime]";
    # the QR helper takes the whole subscription link in ?d= — logging the
    # request URI wrote that secret link into the access log verbatim
    "~^/assets/qr"                   "/[qr]";
}
# the Referer of an ordinary page load can be the subscription or console
# URL itself, so it is redacted by the same rules before it reaches the log
map $http_referer $wave_log_referer {
    default                          $http_referer;
    "~__PANEL__"                     "/[console]";
    "~__P_CORE__"                    "/[realtime]";
    "~__P_V__"                       "/[realtime]";
    "~__P_M__"                       "/[realtime]";
    "~__P_T__"                       "/[realtime]";
    "~__P_U__"                       "/[realtime]";
    "~__P_X__"                       "/[realtime]";
    "~__P_S__"                       "/[realtime]";
    "~/__SUB__/"                     "/[subscription]";
    "~/assets/qr"                    "/[qr]";
}
log_format wave_safe '$remote_addr - $remote_user [$time_local] "$request_method $wave_log_path $server_protocol" '
                     '$status $body_bytes_sent "$wave_log_referer" "$http_user_agent"';
access_log /var/log/nginx/access.log wave_safe;
# real-origin body/range behaviour (http level, where nginx expects it)
max_ranges 8;
client_max_body_size 50m;
charset utf-8;
charset_types text/css application/javascript application/json image/svg+xml text/plain text/xml;
map $http_upgrade $conn_up { default upgrade; '' close; }
# client class: a real site answers a desktop, a phone and a crawler a little
# differently (cache hint, client-hint set). Four classes, first match wins.
map $http_user_agent $wave_ua_class {
__UA_MAP__
}
# the page cache hint this deploy sends per class (wave/uashape.py)
map $wave_ua_class $wave_page_cache {
    default   "__UA_PAGE_CACHE__";
    mobile    "__UA_MOBILE_CACHE__";
    crawler   "__UA_CRAWLER_CACHE__";
}
# panel gate: the wave_k cookie or the X-Wave-Key header, nothing else
map "$__COOKIE_MAP__" $wave_auth_c { default 0; "~^__KEY__$" 1; }
map $http_x_wave_key $wave_auth_h { default 0; "~^__KEY__$" 1; }
map "$wave_auth_c$wave_auth_h" $wave_auth { default 0; "~1" 1; }   # either credential alone passes
# the subscription page's helpers (ping, QR, fonts).
# A visitor who opened the subscription link must get them: the panel cookie is
# about the CONSOLE, not about a user's own subscription page. So they are public
# but neutral — a QR is only drawn for the string it is asked for, ping answers a
# health line, fonts are fonts. Someone who merely finds the path learns nothing
# that says "proxy": the names are ordinary static assets and nothing else here
# is reachable without the cookie.
map "$wave_auth" $wave_helper { default 0; "1" 1; }
# brute-force brake on the login call (works even when the account service is restarting)
limit_req_zone $wave_client_ip zone=wave_login:10m rate=__LGRATE__r/m;
# QR rendering and the health line are cheap per call but not free; a modest
# per-address ceiling keeps one client from spending the box on either
limit_req_zone $wave_client_ip zone=wave_helper:10m rate=60r/m;
limit_req_status 429;
# per-persona ceiling on simultaneous connections from one IP (generous but finite:
# a website can have many connections, one visitor does not open 200 of them).
# $wave_client_ip = the real visitor address: it is rebuilt by /etc/nginx/client-ip.inc
# (only when this container really sits behind a trusted edge), never taken from a
# header a visitor could set. The include is http-level (geo/set_real_ip_from live there).
limit_conn_zone $wave_client_ip zone=wave_perip:10m;
include /etc/nginx/runtime.d/client-ip.inc;
# relay: optional ceiling on simultaneous forwarded streams (idea from avaco-railway MAX_INFLIGHT); zone always declared
limit_conn_zone $server_name zone=wave_relay_conn:1m;
# ⚡ encrypted realtime transport: keep warm connections to the core instead of opening a new one each request
upstream realtime_v { server 127.0.0.1:2008 max_fails=0; keepalive __UP_KEEPALIVE__; keepalive_requests 200000; keepalive_timeout __UPSTREAM_IDLE__s; }
upstream realtime_v_su { server 127.0.0.1:2009 max_fails=0; keepalive __UP_KEEPALIVE_HALF__; keepalive_requests 200000; keepalive_timeout __UPSTREAM_IDLE__s; }
server {
  # plain HTTP/1.1 + h2c: no backlog, no reuseport (both break accept inside container
  # network namespaces / nginx 1.22). http2 stays: XHTTP inbound needs it, WebSocket does not.
  # No http2 parameter here: on nginx 1.22 a cleartext `listen ... http2`
  # socket speaks h2c prior-knowledge only and refuses HTTP/1.1, so browsers
  # and health probes behind the edge got connection resets (CI boot probe
  # 000 while nginx was up). The edge terminates HTTP/2 and talks 1.1 here.
  listen 8080 default_server;
  include /etc/nginx/conf.d/listen-extra.inc;

  server_name _;
  server_tokens off;
  # strip backend identity once, for every location, instead of repeating it in
  # each block: a route added later cannot forget it
  proxy_hide_header Server;
  proxy_hide_header X-Powered-By;
  proxy_hide_header X-Backend-Server;
  proxy_hide_header X-Runtime;
  proxy_hide_header Via;
  tcp_nodelay on;
  # the access-control pair a same-origin JSON API answers with. Locations that
  # need a narrower rule set their own (the realtime paths do); nginx accumulates
  # add_header, so this is the baseline the probe sees everywhere.
  add_header Access-Control-Allow-Origin "https://$host" always;   # $scheme is http behind the edge; the real origin is https
  add_header Access-Control-Allow-Methods "GET, POST, OPTIONS" always;
  keepalive_requests __CONN_REQUESTS__;
  keepalive_timeout __KEEPALIVE__s;      # from the install's connection shape (wave/h2shape.py)
  limit_conn wave_perip __MAXCONN__;     # generous, persona-shaped per-IP connection ceiling

  # A real origin answers a request for a host name it does not serve with a
  # redirect to the one it does, not with its home page. A scanner that cycles
  # Host or SNI values therefore sees ordinary vhost behaviour here, and the site
  # stays bound to the name it was installed for.
  # (The renderer leaves the block below empty when no domain is known, so an
  # install without a name keeps serving on its first server.)
  __HOST_REDIRECT__
  # HTTP/2 shape of a real web origin: many streams per connection and a header
  # budget that matches what browsers actually send. Written with directives that
  # exist on nginx 1.22 (the version this image ships) — the deprecated h2 knobs
  # are replaced by the general connection/large-header equivalents.
  http2_max_concurrent_streams __H2_STREAMS__;
  large_client_header_buffers __HEADER_BUFFERS__;
  client_body_timeout        __CBT__s;
  client_header_timeout      __CHT__s;
  send_timeout               __ST__s;
  reset_timedout_connection  __RESET__;
  # MIME table identical to a stock web server (a missing type is a fingerprint)
  include /etc/nginx/mime.types;
  default_type application/octet-stream;
  limit_conn_status 503;                 # over the ceiling -> the website's own 50x page, never nginx's default
  __BROTLI__
  absolute_redirect off;            # redirects stay relative: never leak the internal port or http://
  proxy_buffering off;
  proxy_request_buffering off;
  # every 404 (unknown path, closed panel part, wrong method on a config path) is the website's own 404 page
  error_page 404 /__wave_404.html;
  # a rate-limited answer is a website's own 429 page, not an empty nginx default
  error_page 429 /__wave_429.html;
  location = /__wave_429.html { internal; root /opt/unboundwave/site; add_header Cache-Control "no-store" always;  }
  # an invalid request on an XHTTP path: Xray answers 400, the visitor sees the website's own 404
  error_page 400 =404 /__wave_404.html;
  location = /__wave_404.html { internal; root /opt/unboundwave/site; add_header Cache-Control "no-cache" always;  }
  # a backend that is restarting shows the website's own "be right back" page, never nginx's default error page
  error_page 500 502 503 504 /__wave_50x.html;
  location = /__wave_50x.html { internal; root /opt/unboundwave/site; add_header Cache-Control "no-store" always;  }

  # deploy healthcheck: 200 when the real panel answers, body says nothing about what runs here.
  # It must not queue behind slow work: a health line has a hard deadline, no client
  # body, its own tiny buffers and it is exempt from the connection ceiling, so a
  # busy site can never make a working container look dead (the false-unhealthy
  # case that used to restart healthy stacks). nginx still answers it in microseconds
  # through the account service, which is the only upstream it needs.
  location = /healthz {
    access_log off;
    # no limit_conn of its own: it inherits the per-IP ceiling, so slow
    # clients from other addresses cannot fill a shared health zone and
    # starve the platform probe (which arrives from its own peer address)
    limit_req zone=wave_helper burst=20 nodelay;
    limit_req_status 429;
    client_max_body_size 1k;   # not 0: in nginx 0 means "no limit", and this line takes no body
    proxy_buffering on;
    proxy_read_timeout 5s;
    proxy_connect_timeout 2s;
    proxy_pass http://127.0.0.1:8090/wave-api/healthz;
  }

  # small public API surface a website of this kind would plausibly have
  location = /api/v1/status  { default_type application/json; add_header Cache-Control "no-store" always; add_header X-Content-Type-Options "nosniff" always; add_header Referrer-Policy "strict-origin-when-cross-origin" always; add_header X-Request-Id $request_id always; return 200 '{"status":"ok","version":"2.0.0"}'; }
  location = /api/v1/version { default_type application/json; add_header Cache-Control "no-store" always; add_header X-Content-Type-Options "nosniff" always; add_header Referrer-Policy "strict-origin-when-cross-origin" always; add_header X-Request-Id $request_id always; return 200 '{"version":"2.0.0"}'; }
  # page-view beacon: an ordinary analytics pixel. It stores nothing, proxies
  # nowhere and answers a body-less 204, which is exactly what the endpoint of a
  # real product site returns. The path is per deploy (wave/beacon.py).
  location = __BEACON__ {
    access_log off;
    if ($request_method !~ ^(POST|OPTIONS)$) { return 405; }
    if ($request_method = OPTIONS) { return 204; }
    limit_req zone=wave_helper burst=8 nodelay;
    limit_req_status 429;
    client_max_body_size 2k;
    default_type application/json;
    add_header Cache-Control "no-store" always;
    add_header X-Content-Type-Options "nosniff" always;
    add_header Access-Control-Allow-Origin "$scheme://$host" always;
    add_header Access-Control-Allow-Headers "content-type" always;
    add_header Access-Control-Allow-Methods "POST, OPTIONS" always;
    add_header X-Request-Id $request_id always;
    return 204;
  }

  # ---------------------------------------------------------------- the website everyone sees
  include /etc/nginx/conf.d/site.inc;

  # ---------------------------------------------------------------- subscription (token protected by Marzban itself)
  location ^~ /__SUB__/ {
    proxy_pass http://127.0.0.1:8000;
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-Proto https;
    proxy_set_header X-Forwarded-For $wave_client_ip;
    proxy_set_header X-Real-IP "";
    proxy_hide_header Server;
    proxy_hide_header Via;
    proxy_hide_header X-Powered-By;
    proxy_hide_header X-Backend-Server;
    proxy_hide_header X-Runtime;
    proxy_intercept_errors on;      # a wrong or revoked token gets the website's 404, not the panel's JSON error
    add_header Cache-Control "no-store" always;
    add_header Referrer-Policy same-origin always;
    add_header X-Robots-Tag "noindex, nofollow" always;
  }
  # the subscription page's own helpers (ping + QR), on neutral asset names
  location = /assets/ping { access_log off; limit_req zone=wave_helper burst=20 nodelay; client_max_body_size 1k; proxy_pass http://127.0.0.1:8090/wave-api/health; add_header Cache-Control "no-store" always;  }
  location = /assets/qr {
    access_log off;   # ?d= carries the secret subscription link
    limit_req zone=wave_helper burst=12 nodelay;
    limit_req_status 429;
    client_max_body_size 1k;   # a GET helper: without this it inherited the 50m site ceiling
    proxy_pass http://127.0.0.1:8090/wave-api/qr$is_args$args;
    add_header Cache-Control "private, max-age=3600";
  }
  location ^~ /assets/fonts/ {
    alias /opt/unboundwave/fonts/;
    types { font/woff2 woff2; }
    add_header Cache-Control "public, max-age=31536000, immutable";
  }

  # ---------------------------------------------------------------- config paths
  # WebSocket / HTTPUpgrade: only a real upgrade request reaches Xray; a browser or a scanner gets the website's 404
  location = __P_CORE__ { if ($http_upgrade !~* "^websocket$") { return 404; } proxy_pass http://127.0.0.1:2004; include /etc/nginx/upgrade.inc; }
  location = __P_V__    { if ($http_upgrade !~* "^websocket$") { return 404; } proxy_pass http://127.0.0.1:2001; include /etc/nginx/upgrade.inc; }
  location = __P_M__    { if ($http_upgrade !~* "^websocket$") { return 404; } proxy_pass http://127.0.0.1:2002; include /etc/nginx/upgrade.inc; }
  location = __P_T__    { if ($http_upgrade !~* "^websocket$") { return 404; } proxy_pass http://127.0.0.1:2003; include /etc/nginx/upgrade.inc; }
  location = __P_U__    { if ($http_upgrade !~* "^websocket$") { return 404; } proxy_pass http://127.0.0.1:2005; include /etc/nginx/upgrade.inc; }
  # encrypted realtime transport only: ordinary HTTP/1.1 + HTTP/2 GET / POST requests with random padding;
  # the bodies are authenticated ciphertext, so the edge only sees random bytes (no plaintext variant is served)
  location ^~ __P_X__ {
    if ($request_method !~ ^(GET|POST)$) { return 404; }
    add_header Cache-Control "no-store" always;
    add_header X-Content-Type-Options "nosniff" always;
    add_header Referrer-Policy "strict-origin-when-cross-origin" always;
    # the header set a browser's fetch() to a same-origin JSON API actually sees
    add_header Vary "Accept-Encoding" always;
    add_header Access-Control-Allow-Origin "$scheme://$host" always;
    add_header Access-Control-Allow-Methods "GET, POST, OPTIONS" always;
    add_header Timing-Allow-Origin "$scheme://$host" always;
    add_header X-Request-Id $request_id always;
    proxy_pass http://realtime_v;
    proxy_set_header Host $host;
    proxy_http_version 1.1;
    proxy_set_header Connection "";
    # the request context an ordinary API call carries (what fetch() from the site sends)
    proxy_set_header Accept "application/json, text/plain, */*";
    proxy_set_header Accept-Language $http_accept_language;
    proxy_set_header Accept-Encoding "gzip, deflate, br";
    proxy_set_header Origin $http_origin;
    proxy_set_header Sec-Fetch-Mode "cors";
    proxy_set_header Sec-Fetch-Site "same-origin";
    proxy_set_header Sec-Fetch-Dest "empty";
    proxy_set_header User-Agent $http_user_agent;
    proxy_set_header X-Forwarded-Proto https;
    proxy_buffering off;
    proxy_request_buffering off;
    proxy_socket_keepalive on;
    proxy_connect_timeout 5s;
    proxy_read_timeout __PROXY_READ__s;
    proxy_send_timeout __PROXY_READ__s;
    proxy_hide_header Server;
    proxy_hide_header Via;
    proxy_hide_header X-Powered-By;
    proxy_hide_header X-Backend-Server;
    proxy_hide_header X-Runtime;
    proxy_intercept_errors on;
    client_max_body_size 0;
    access_log off;
  }
  location ^~ __P_S__ {
    if ($request_method !~ ^(GET|POST)$) { return 404; }
    add_header Cache-Control "no-store" always;
    add_header X-Content-Type-Options "nosniff" always;
    add_header Referrer-Policy "strict-origin-when-cross-origin" always;
    add_header Vary "Accept-Encoding" always;
    add_header Access-Control-Allow-Origin "$scheme://$host" always;
    add_header Access-Control-Allow-Methods "GET, POST, OPTIONS" always;
    add_header Timing-Allow-Origin "$scheme://$host" always;
    add_header X-Request-Id $request_id always;
    proxy_pass http://realtime_v_su;
    proxy_http_version 1.1;
    proxy_set_header Host $host;
    proxy_set_header Connection "";
    proxy_set_header Accept "application/json, text/plain, */*";
    proxy_set_header Accept-Language $http_accept_language;
    proxy_set_header Accept-Encoding "gzip, deflate, br";
    proxy_set_header Origin $http_origin;
    proxy_set_header Sec-Fetch-Mode "cors";
    proxy_set_header Sec-Fetch-Site "same-origin";
    proxy_set_header Sec-Fetch-Dest "empty";
    proxy_set_header User-Agent $http_user_agent;
    proxy_set_header X-Forwarded-Proto https;
    proxy_buffering off;
    proxy_request_buffering off;
    proxy_socket_keepalive on;
    proxy_connect_timeout 5s;
    proxy_read_timeout __PROXY_READ__s;
    proxy_send_timeout __PROXY_READ__s;
    proxy_hide_header Server;
    proxy_hide_header Via;
    proxy_hide_header X-Powered-By;
    proxy_hide_header X-Backend-Server;
    proxy_hide_header X-Runtime;
    proxy_intercept_errors on;
    client_max_body_size 0;
    access_log off;
  }
  # old paths of WAVE v12 and before (only when WAVE_OLD_PATHS=1)
  include /etc/nginx/conf.d/legacy-routes.inc;
  # relay to another core server (only when WAVE_RELAY_TARGET is set)
  include /etc/nginx/conf.d/forward.inc;

  # ---------------------------------------------------------------- panel (secret path + cookie)
  location = __PANEL__ { return 302 __PANEL__/; }
  location ^~ __PANEL__/ {
    proxy_next_upstream error timeout http_502 http_503 http_504;
    proxy_next_upstream_tries 3;
    proxy_next_upstream_timeout 10s;
    add_header Set-Cookie "__CKNAME__=__KEY__; Path=/; Max-Age=__CKAGE__; HttpOnly; Secure; SameSite=__CKSS__" always;
    add_header Cache-Control "no-store" always;
    add_header X-Robots-Tag "noindex, nofollow" always;
    add_header Referrer-Policy no-referrer always;
    proxy_pass http://127.0.0.1:8000;
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-Proto https;
    proxy_set_header X-Forwarded-For $wave_client_ip;
    proxy_set_header X-Real-IP "";
    proxy_set_header Accept-Encoding "";
    proxy_hide_header Server;
    proxy_hide_header Via;
    proxy_hide_header X-Powered-By;
    proxy_hide_header X-Backend-Server;
    proxy_hide_header X-Runtime;
    sub_filter_once on;
    sub_filter '<title>Marzban</title>' '<title>__BRAND__</title>';
    sub_filter '</head>' '<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover"><meta name="theme-color" content="#7c5cff"><meta name="robots" content="noindex,nofollow"><script>window.WAVE_PANEL="__PANEL__/";window.WAVE_REPO="__REPO__";</script><link rel="stylesheet" href="/wave.css?v=8"><script src="/wave.js?v=8"></script></head>';
  }
  # 🚪 reseller entrance: remembers "reseller" on this device, then opens the normal login
  location = __PANEL__/agent/ {
    add_header Set-Cookie "__CKNAME__=__KEY__; Path=/; Max-Age=__CKAGE__; HttpOnly; Secure; SameSite=__CKSS__" always;
    add_header Cache-Control "no-store" always;
    default_type text/html; charset utf-8;
    return 200 '<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex"><title>__BRAND__</title><body style="background:#1a202c"><script>try{localStorage.setItem("wave-agent","1")}catch(e){}location.replace("__PANEL__/")</script><noscript><a href="__PANEL__/">Login</a></noscript></body>';
  }
  # 💎 donation page of the original WAVE author (credit to upstream), only inside the panel
  location = __PANEL__/donate { return 301 __PANEL__/donate/; }
  location = __PANEL__/donate/ {
    if ($wave_auth = 0) { return 404; }
    root /opt/unboundwave; try_files /donate.html =404; default_type text/html; charset utf-8;
    sub_filter_once off; sub_filter '"/dashboard/"' '"__PANEL__/"'; sub_filter 'href="/dashboard/"' 'href="__PANEL__/"';
    add_header Cache-Control "no-cache"; add_header X-Content-Type-Options nosniff; add_header Referrer-Policy no-referrer;
  }
  location = __PANEL__/donate/config.js { if ($wave_auth = 0) { return 404; } root /opt/unboundwave; try_files /donate-config.js =404; default_type application/javascript; charset utf-8; add_header Cache-Control "no-cache";  }
  location = /wave-api/config.js { if ($wave_auth = 0) { return 404; } root /opt/unboundwave; try_files /donate-config.js =404; default_type application/javascript; charset utf-8; add_header Cache-Control "no-cache";  }

  # everything below exists only for a browser that opened the panel (cookie) or a tool with the X-Wave-Key header
  location = /wave.css { if ($wave_auth = 0) { return 404; } alias /opt/unboundwave/wave.css; default_type text/css; add_header Cache-Control "no-cache";  }
  location = /wave.js  { if ($wave_auth = 0) { return 404; } alias /opt/unboundwave/wave.js;  default_type application/javascript; add_header Cache-Control "no-cache";  }
  location = /wave-status { if ($wave_auth = 0) { return 404; } access_log off; proxy_pass http://127.0.0.1:8090/wave-api/operator-status; proxy_set_header Authorization $http_authorization; add_header Cache-Control "no-store" always; error_page 502 504 = @gate_down; }
  # 📊 operator metrics, in the shape a normal admin dashboard exposes them: plain
  # JSON counters behind the panel cookie. It says nothing about what runs here
  # (no product name, no protocol) and it is not linked from the public site.
  location = /wave-metrics {
    if ($wave_auth = 0) { return 404; }
    access_log off;
    default_type application/json; charset utf-8;
    add_header Cache-Control "no-store" always;
    add_header X-Content-Type-Options "nosniff" always;
    proxy_pass http://127.0.0.1:8090/wave-api/operator-metrics;
    proxy_set_header Authorization $http_authorization;
    error_page 502 504 = @gate_down;
  }
  # the panel's own scripts and icons (Marzban serves them on /statics/)
  location ^~ /statics/ {
    proxy_next_upstream error timeout http_502 http_503 http_504;
    proxy_next_upstream_tries 3;
    if ($wave_auth = 0) { return 404; }
    proxy_pass http://127.0.0.1:8000;
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-Proto https;
    proxy_set_header X-Forwarded-For $wave_client_ip;
    proxy_set_header X-Real-IP "";
    proxy_set_header Accept-Encoding "";
    proxy_set_header If-None-Match "";
    proxy_set_header If-Modified-Since "";
    proxy_hide_header ETag;
    proxy_hide_header Last-Modified;
    proxy_hide_header Server;
    proxy_hide_header Via;
    proxy_hide_header X-Powered-By;
    proxy_hide_header X-Backend-Server;
    proxy_hide_header X-Runtime;
    add_header Cache-Control "private, max-age=86400";
    sub_filter_types application/javascript text/javascript;
    sub_filter_once off;
    sub_filter '"https://github.com/Gozargah/Marzban"' '"__REPO__"';
    sub_filter '"https://github.com/Gozargah"' '"__REPO__"';
  }
  # ⚡ account service (change admin username/password, resellers, lock screen)
  location /wave-api/ {
    if ($wave_auth = 0) { return 404; }
    proxy_pass http://127.0.0.1:8090;
    proxy_set_header X-Wave-Remote $wave_client_ip;
    proxy_set_header X-Wave-Real "";
    proxy_set_header X-Wave-XFF "";
    proxy_set_header X-Forwarded-For $wave_client_ip;
    proxy_set_header X-Real-IP "";
    client_max_body_size 8k;
    add_header Cache-Control "no-store" always;
  }

  # 🤝 reseller panels: these calls pass through the limit gate (login, user create / edit / delete / reset / next plan, bulk delete)
  #    Every one of them FAILS CLOSED: when the account service is down, the request
  #    waits with the website's own 503 instead of falling through to the panel.
  #    (Only the login itself is different: it is rate-limited by nginx and may go
  #    straight to the panel, because a dead gate must not lock the owner out.)
  location = /api/admin/token {
    if ($wave_auth = 0) { return 404; }
    limit_req zone=wave_login burst=10 nodelay;
    proxy_pass http://127.0.0.1:8090; include /etc/nginx/api-forward.inc;
    # The login is fail-closed: a dead gate must not skip the "disabled reseller"
    # check or the per-account lock counters. Marzban's console posts here too, so
    # while the account service restarts the owner cannot sign in either — that is
    # the accepted cost of not having a second, ungated door into the panel. (An
    # earlier attempt proxied the console's own /api/ straight to the panel; it did
    # not work, because Marzban serves its API at /api/ and not under the dashboard
    # path, and making it work would have let any reseller skip the gate entirely:
    # the same cookie is handed out by __PANEL__/agent/.)
    error_page 502 504 = @gate_down; error_page 404 /__wave_404.html; error_page 429 /__wave_429.html;
  }
  location = /api/user {
    if ($wave_auth = 0) { return 404; }
    proxy_pass http://127.0.0.1:8090; include /etc/nginx/api-forward.inc;
    error_page 502 504 = @gate_down; error_page 404 /__wave_404.html;
  }
  location = /api/users/expired {
    if ($wave_auth = 0) { return 404; }
    proxy_pass http://127.0.0.1:8090; include /etc/nginx/api-forward.inc;
    error_page 502 504 = @gate_down; error_page 404 /__wave_404.html;
  }
  location ~ ^/api/user/[^/]+(/reset|/revoke_sub|/active-next)?$ {
    if ($wave_auth = 0) { return 404; }
    proxy_pass http://127.0.0.1:8090; include /etc/nginx/api-forward.inc;
    error_page 502 504 = @gate_down; error_page 404 /__wave_404.html;
  }
  location @gate_down { default_type application/json; add_header Retry-After 3 always; return 503 '{"detail":"سرویس در حال راه‌اندازی دوباره است. چند ثانیه دیگر دوباره امتحان کنید."}'; }

  # Core config is read-only AND sudo-only: it contains the Reality private
  # key, so it must pass the account-service gate like every other /api route
  # instead of going straight to the panel, where any authenticated reseller
  # could read it. The gate refuses non-sudo callers; non-GET stays 403 here.
  location = /api/core/config {
    if ($wave_auth = 0) { return 404; }
    if ($request_method != GET) { return 403; }
    proxy_pass http://127.0.0.1:8090; include /etc/nginx/api-forward.inc;
    error_page 502 504 = @gate_down; error_page 404 /__wave_404.html;
  }

  location /api/ {
    if ($wave_auth = 0) { return 404; }
    # Everything that did not match a gated route above still passes the account
    # service first: a reseller's writes are held to its limits there, and a panel
    # version that grows new routes can never slip past the gate by accident.
    # Sudo callers are recognised from their token (read-only look-up); anyone
    # else is forwarded verbatim after the check. Websockets keep the panel path.
    proxy_pass http://127.0.0.1:8090;
    proxy_http_version 1.1;
    proxy_set_header Upgrade $http_upgrade;      # dashboard live logs (websocket)
    proxy_set_header Connection $conn_up;
    proxy_read_timeout 1h;
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-Proto https;
    proxy_set_header X-Forwarded-For $wave_client_ip;
    proxy_set_header X-Real-IP "";
    proxy_set_header X-Wave-Remote $wave_client_ip;
    proxy_set_header X-Wave-Real "";
    proxy_set_header X-Wave-XFF "";
    proxy_hide_header Server;
    proxy_hide_header Via;
    proxy_hide_header X-Powered-By;
    proxy_hide_header X-Backend-Server;
    proxy_hide_header X-Runtime;
    # fail closed: when the account service is down the request waits with the
    # website's own 503. Falling through to the panel here would let an
    # unmodelled write (or a login that should be rate-limited) skip the gate.
    error_page 502 504 = @gate_down;
  }
  # Marzban's interactive docs / schema never exist from the outside
  location = /openapi.json { return 404; }
  location = /docs { return 404; }
  location = /redoc { return 404; }
}
