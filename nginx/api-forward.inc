proxy_http_version 1.1;
proxy_set_header Host $host;
proxy_set_header Connection "";
proxy_set_header X-Forwarded-Proto https;
proxy_set_header X-Forwarded-For $wave_client_ip;
proxy_set_header X-Real-IP "";
# browser-like request context forwarded to the panel (a real web app sends these)
proxy_set_header Accept-Language $http_accept_language;
proxy_set_header Accept $http_accept;
proxy_request_buffering on;
proxy_buffering on;
client_max_body_size 1m;
proxy_connect_timeout 2s;
proxy_read_timeout 70s;
# hide backend identity — the panel should not advertise its stack
# (the full set: defining any proxy_hide_header here drops the server-level set)
proxy_hide_header Server;
proxy_hide_header Via;
proxy_hide_header X-Powered-By;
proxy_hide_header X-Backend-Server;
proxy_hide_header X-Runtime;
# real visitor ip for the login lock (these always overwrite whatever the browser sent)
proxy_set_header X-Wave-Remote $wave_client_ip;
proxy_set_header X-Wave-Real "";
proxy_set_header X-Wave-XFF "";
