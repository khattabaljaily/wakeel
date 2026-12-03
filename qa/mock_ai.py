"""Local stand-in for Claude (/v1/messages, streamed) and DeepSeek (/chat/completions). The mode in /tmp/wk_kt/mock_mode decides:
good | 401 | 429 | 500 | garbage | refusal | slow. A structured call gets an instance generated from its own JSON schema; a text call
gets an SVG when the prompt asks for one, else a short Arabic text with an XSS probe."""
import json, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
MODE = '/tmp/wk_kt/mock_mode'
PROBE = 'نص تجريبي <script>alert(77)</script>'
SVG = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 794 1123"><rect width="794" height="120" fill="#123456"/>'
       '<script>alert(1)</script><text x="40" y="80" fill="#fff" onclick="alert(2)">شركة</text></svg>')

def inst(s, defs=None, key=''):
    defs = defs or s.get('$defs') or s.get('definitions') or {}
    if '$ref' in s: return inst(defs[s['$ref'].split('/')[-1]], defs, key)
    for k in ('anyOf', 'oneOf'):
        if k in s: return inst(s[k][0], defs, key)
    if 'enum' in s: return s['enum'][0]
    t = s.get('type'); t = t[0] if isinstance(t, list) else t
    if t == 'object' or 'properties' in s:
        return {k: inst(v, defs, k) for k, v in (s.get('properties') or {}).items()}
    if t == 'array': return [inst(s.get('items') or {'type': 'string'}, defs, key) for _ in range(max(1, s.get('minItems', 1)))]
    if t == 'integer': return max(s.get('minimum', 1), 1)
    if t == 'number': return max(s.get('minimum', 1), 1)
    if t == 'boolean': return False
    if 'color' in key or 'colour' in key: return '#123456'
    if 'date' in key: return '2026-12-15'
    if 'time' in key: return '10:00'
    if 'language' in key: return 'ar'
    return PROBE

class H(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get('Content-Length', 0))) or b'{}')
        mode = open(MODE).read().strip()
        open('/tmp/wk_kt/mock_hits', 'a').write(f'{mode} {self.path} {body.get("model")}\n')
        if mode == 'slow': time.sleep(300)
        err = {'401': (401, 'authentication_error'), '429': (429, 'rate_limit_error'), '500': (500, 'api_error')}.get(mode)
        if err:
            b = json.dumps({'type': 'error', 'error': {'type': err[1], 'message': 'mock key sk-kt-SECRET'}}).encode()
            self.send_response(err[0]); self.send_header('Content-Type', 'application/json'); self.send_header('Content-Length', str(len(b)))
            self.send_header('retry-after', '0'); self.end_headers(); self.wfile.write(b); return
        schema = ((body.get('output_config') or {}).get('format') or {}).get('schema')
        if self.path.endswith('/chat/completions'):
            txt = body['messages'][-1]['content']
            i = txt.rfind('JSON Schema exactly')
            sch = json.loads(txt[txt.index('\n', i) + 1:]) if i > 0 else None
            content = 'not json' if mode == 'garbage' else json.dumps(inst(sch) if sch else {'text': PROBE}, ensure_ascii=False)
            b = json.dumps({'choices': [{'message': {'content': content, 'role': 'assistant'}, 'finish_reason': 'stop'}],
                            'usage': {'prompt_tokens': 100, 'completion_tokens': 50}, 'model': body.get('model')}).encode()
            self.send_response(200); self.send_header('Content-Type', 'application/json'); self.send_header('Content-Length', str(len(b))); self.end_headers(); self.wfile.write(b); return
        if mode == 'garbage': text = 'not json {{{'
        elif schema: text = json.dumps(inst(schema), ensure_ascii=False)
        else:
            sysp = json.dumps(body.get('system', '')) + json.dumps(body.get('messages', ''))[:4000]
            text = SVG if 'SVG' in sysp or 'svg' in sysp else PROBE
        stop = 'refusal' if mode == 'refusal' else 'end_turn'
        ev = [('message_start', {'type': 'message_start', 'message': {'id': 'msg_kt', 'type': 'message', 'role': 'assistant', 'model': body.get('model'),
               'content': [], 'stop_reason': None, 'stop_sequence': None, 'usage': {'input_tokens': 100, 'output_tokens': 1}}}),
              ('content_block_start', {'type': 'content_block_start', 'index': 0, 'content_block': {'type': 'text', 'text': ''}}),
              ('content_block_delta', {'type': 'content_block_delta', 'index': 0, 'delta': {'type': 'text_delta', 'text': text}}),
              ('content_block_stop', {'type': 'content_block_stop', 'index': 0}),
              ('message_delta', {'type': 'message_delta', 'delta': {'stop_reason': stop, 'stop_sequence': None}, 'usage': {'output_tokens': 50}}),
              ('message_stop', {'type': 'message_stop'})]
        if not body.get('stream'):
            b = json.dumps({'id': 'msg_kt', 'type': 'message', 'role': 'assistant', 'model': body.get('model'), 'content': [{'type': 'text', 'text': text}],
                            'stop_reason': stop, 'stop_sequence': None, 'usage': {'input_tokens': 100, 'output_tokens': 50}}).encode()
            self.send_response(200); self.send_header('Content-Type', 'application/json'); self.send_header('Content-Length', str(len(b))); self.end_headers(); self.wfile.write(b); return
        out = ''.join(f'event: {e}\ndata: {json.dumps(d, ensure_ascii=False)}\n\n' for e, d in ev).encode()
        self.send_response(200); self.send_header('Content-Type', 'text/event-stream'); self.send_header('Content-Length', str(len(out))); self.end_headers(); self.wfile.write(out)
    def log_message(self, *a): pass
ThreadingHTTPServer(('127.0.0.1', 8799), H).serve_forever()
