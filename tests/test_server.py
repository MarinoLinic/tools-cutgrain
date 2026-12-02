import json
import threading
import unittest
import urllib.request
import urllib.error
from http.server import ThreadingHTTPServer
from pathlib import Path
from video_tools.server import State, make_handler


class LocalServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.state=State()
        cls.server=ThreadingHTTPServer(('127.0.0.1',0),make_handler(cls.state))
        cls.thread=threading.Thread(target=cls.server.serve_forever,daemon=True)
        cls.thread.start()
        cls.base=f'http://127.0.0.1:{cls.server.server_port}'

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown();cls.server.server_close();cls.thread.join()

    def request(self, route, data=None, headers=None, authorized=True):
        h={'X-VT-Token':self.state.token} if authorized else {}
        h.update(headers or {})
        if data is not None:h['Content-Type']='application/json'
        r=urllib.request.Request(self.base+route,headers=h,
                                 data=json.dumps(data).encode() if data is not None else None)
        try:
            with urllib.request.urlopen(r,timeout=5) as response:
                return response.status,response.headers,response.read()
        except urllib.error.HTTPError as e:
            return e.code,e.headers,e.read()

    def test_session_token_required(self):
        status,_,body=self.request('/api/config',authorized=False)
        self.assertEqual(status,403)
        status,_,body=self.request('/api/config')
        self.assertEqual(status,200)
        self.assertIn('mp4',json.loads(body)['formats'])

    def test_cross_origin_and_host_rejected(self):
        status,_,_=self.request('/api/import',{'paths':['anything']},headers={'Origin':'https://example.com'})
        self.assertEqual(status,403)
        status,_,_=self.request('/api/config',headers={'Host':'example.com'})
        self.assertEqual(status,403)

    def test_unregistered_paths_not_served(self):
        self.assertEqual(self.request('/media?id=C:/Windows/win.ini')[0],404)
        self.assertEqual(self.request('/../../README.md')[0],404)

    def test_media_byte_ranges(self):
        source=Path(__file__).resolve()
        key=self.state.register(source)
        status,headers,body=self.request('/media?id='+key,headers={'Range':'bytes=0-15'})
        self.assertEqual(status,206)
        self.assertEqual(body,source.read_bytes()[:16])
        self.assertIn('bytes 0-15/',headers['Content-Range'])
        self.assertEqual(self.request('/media?id='+key,headers={'Range':'bytes=999999999-'})[0],416)

    def test_invalid_project_fails_cleanly(self):
        status,_,body=self.request('/api/validate',{'project':{'clips':[]}})
        self.assertEqual(status,400)
        self.assertIn('clips',json.loads(body)['error'])


if __name__=='__main__':unittest.main()
