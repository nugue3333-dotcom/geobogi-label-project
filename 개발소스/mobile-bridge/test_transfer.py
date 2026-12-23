import json
import socket
import subprocess
import tempfile
import unittest
from pathlib import Path
from cryptography.exceptions import InvalidTag
from receiver import receive, clean

class Transfer(unittest.TestCase):
    def test_roundtrip(self):
        with tempfile.TemporaryDirectory() as temp:
            src = Path("../mobile-android-designer/app/src/main/java/com/geoboki/labeldesigner")
            subprocess.run(["javac","-encoding","UTF-8","-d",temp,str(src/"PcTransfer.java"),"TransferCheck.java"],check=True)
            data = {"version":1, "label":{"width_mm":50,"height_mm":30},
                    "elements":[dict(type="barcode",barcode_type="code128",x=1,y=2,width=30,height=10,
                                     rotation=0,text="00123",field="SKU",text_size_mm=3,stroke_mm=.4),
                                dict(type="text",x=4,y=18,width=20,height=5,rotation=0,text="채움",text_size_mm=4,stroke_mm=.3)]}
            path = Path(temp)/"mobile.json"
            path.write_text(json.dumps(data,ensure_ascii=False),encoding="utf-8")
            with socket.socket() as server:
                server.bind(("127.0.0.1",0))
                server.listen()
                server.settimeout(12)
                for ok in [True,False]:
                    with subprocess.Popen(["java","-cp",temp,"com.geoboki.labeldesigner.TransferCheck",
                            str(server.getsockname()[1]),"ABCD-EFGH-IJKL-MNOP",str(path)], stderr=subprocess.PIPE) as proc:
                        with server.accept()[0] as client:
                            client.settimeout(8)
                            if ok:
                                result,ack=receive(client,"ABCDEFGHIJKLMNOP")
                                client.sendall(ack)
                                self.assertEqual([i["text"] for i in result["elements"]],["00123","채움"])
                                self.assertEqual(result["elements"][0]["field"],"")
                            else:
                                with self.assertRaises(InvalidTag): receive(client,"ZBCDEFGHIJKLMNOP")
                        self.assertEqual(proc.wait(timeout=10)==0,ok)
            for change in [dict(text="{{SKU}}"),dict(text="A\nB"),dict(width=200),dict(type="image"),
                           dict(printable=False),dict(locked=True),dict(printable=0),dict(reverse=True),
                           dict(serialization={"mode":"increase"}),dict(review_source="ocr_estimate")]:
                bad=json.loads(json.dumps(data))
                bad["elements"][0].update(change)
                with self.assertRaises(ValueError): clean(json.dumps(bad))

if __name__ == "__main__":
    unittest.main()
