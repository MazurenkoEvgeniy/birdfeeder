import socket,sys,unittest
from pathlib import Path
from unittest.mock import patch,MagicMock
from urllib.error import HTTPError
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'controller/scripts'))
from feeder_http import request_json,AddressHTTPSConnection

class FailoverTests(unittest.TestCase):
 def test_network_failure_tries_alternate_and_keeps_identity(self):
  first=MagicMock();first.request.side_effect=socket.timeout()
  second=MagicMock();second.getresponse.return_value.status=200;second.getresponse.return_value.read.return_value=b'{"sequence":7}'
  with patch('feeder_http.AddressHTTPSConnection',side_effect=[first,second]) as factory:
   result=request_json({'url':'https://site.example:8443','token':'test','fallback_ips':['192.0.2.2']},'/sync/status')
   self.assertEqual(result,{'sequence':7})
   self.assertEqual([c.args[:3] for c in factory.call_args_list],[('site.example',8443,'site.example'),('site.example',8443,'192.0.2.2')])
   first.close.assert_called_once();second.close.assert_called_once()
 def test_http_errors_are_not_retried(self):
  connection=MagicMock();connection.getresponse.return_value.status=401
  with patch('feeder_http.AddressHTTPSConnection',return_value=connection) as factory:
   with self.assertRaises(HTTPError):request_json({'url':'https://site.example','token':'test','fallback_ips':['192.0.2.2']},'/sync/status')
   self.assertEqual(factory.call_count,1)
 def test_tls_uses_original_server_name(self):
  with patch('feeder_http.ssl.create_default_context') as context,patch('feeder_http.socket.create_connection') as connect:
   c=AddressHTTPSConnection('site.example',8443,'192.0.2.2',35);c.connect()
   connect.assert_called_once_with(('192.0.2.2',8443),timeout=6)
   context.return_value.wrap_socket.assert_called_once_with(connect.return_value,server_hostname='site.example')
