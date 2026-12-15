"""Synthetic labels from the Windows tests. No end-user records."""
import struct
import zlib
from base64 import b64decode

def string(value=""):
    data = value.encode("utf-16-le")
    return b"\xff\xfe\xff" + bytes([len(data) // 2]) + data


def record(kind, name, text, coords, field=""):
    prefix = struct.pack("<III", kind, 2, 7) + string(name) + string(text)
    return (prefix + bytes(9) + struct.pack("<4d", *coords) + string(field)
            + bytes(44) + string() * 2)


def tx(name, text, coords):
    return (record(4, name, text, coords) + bytes(56) + string("Arial")
            + struct.pack("<f", 12) + bytes(61) + string("data") + bytes(16))


def example():
    doc = struct.pack("<II", 2, 7) + string("Demo")
    doc += bytes(5) + struct.pack("<I", 203) + bytes(3) + string() + string("50") + string("30")
    doc += string("path.xlsx") + struct.pack("<IIII", 96, 189, 113, 2)
    doc += struct.pack("<IHHH", 7, 65535, 1, 14) + b"CEntityBarcode"
    doc += record(7, "code", "00123", (10, 4, 100, 20), "SKU")
    doc += bytes(93) + string() * 3 + bytes(28) + string("Arial") + bytes(59) + string() * 2
    doc += struct.pack("<6i", 0, 10, 4, 100, 16, 0)
    doc += tx("", "00123", (40, 17, 40, 17)) + tx("", "00123", (30, 17, 70, 21))
    doc += bytes(52) + struct.pack("<IHHH", 4, 65535, 1, 11) + b"CEntityText"
    return doc + tx("caption", "샘플", (10, 30, 100, 55))

def symbol_example(symbol_id=16, symbol_class=1, value="00123456"):
    """Two independently located codes with variable-length strings between them."""
    data = bytearray(example())
    prefix = record(7, "code", "00123", (10, 4, 100, 20), "SKU")
    start = data.index(prefix) + len(prefix)
    struct.pack_into("<I", data, start + 40, symbol_id)
    start += 93 + 3 * len(string()) + 28 + len(string("Arial"))
    data[start + 18] = symbol_class
    return bytes(data).replace(string("00123"), string(value))

def s(text):
    body = text.encode('utf-16le')
    return b'\xff\xfe\xff' + bytes([len(body)//2]) + body


def name(label):
    return s(label) + bytes(16) + b'\xff\xff'


def header(kind):
    return b'\xff\xff\x01\0' + struct.pack('<H', len(kind)) + kind


def text(title, value, x, y):
    prefix = struct.pack('<5i', x,y,0,0,1) + s('DataSource') + bytes(41) + name(title)
    field = bytearray(1216)
    field[:13] = b'\0'+s('')+bytes(4)+b'\x01\x00\x03\x80'
    field[-40:] = s('(???) ???-????')+s('')+b'\xff'*4
    style = bytearray(328)
    style[:5] = b'\x01'+s('')
    struct.pack_into('<6i',style,147,-300,-300,0,900,900,400)
    struct.pack_into('<i',style,252,900)
    struct.pack_into('<5i',style,308,x-100,y-100,0,0,1)
    return prefix+field+s(value)+style+s('Box Options')+bytes(41)+name('nested')+bytes(4)+b'\xff'*4


def body():
    page = struct.pack('<11i',2100,1200,0,0,0,50,50,2000,1200,1,1) + bytes(43)
    line = (struct.pack('<5i',900,500,0,0,3)+s('Line Options')+bytes(41)+name('divider')
            +struct.pack('<7i',800,900,100,900,900,500,14)+bytes(39))
    frame = (struct.pack('<5i',80,50,0,0,0)+s('Box Options')+bytes(41)+name('frame')
             +struct.pack('<3i',1000,1800,14*256)+bytes(70))
    return (s('BarTender')+s('idbtlf')+page+s('BackgroundPicturePage')+s('form')
            +b'\x01\0\0\0'+s('')+bytes(4)+b'\x01\x02\0\0\0\x04\0'
            +header(b'TextData')+text('key','번호',200,900)+b'\x0d\x80'+text('value','0017',1100,900)
            +header(b'LineData')+line+header(b'BoxData')+frame+struct.pack('<5H',4,14,20,27,29)
            +bytes(32)+header(b'BackgroundData')+s('external.xlsx'))


def archive(data):
    prefix = (b'\r\nBar Tender Format File\r\nDocument: CompatibleVersion=2016 R1; ArchiveVersion=88734\r\n\x1a'
              +struct.pack('<6I',88734,2,0,88734,100,10002)+s('')+bytes(4))
    png = b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=")
    return prefix + (struct.pack("<I", len(png)) + png) * 2 + b'\0\1' + zlib.compress(data)


def sample_bytes(which):
    return archive(body()) if which == 1 else symbol_example()


def sample(which):
    from mobile_reader import convert
    return convert(sample_bytes(which))
