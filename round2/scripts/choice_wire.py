"""Lossless choice-wire v1 decoder. Trace offsets are frozen kernel ABI."""
import base64,binascii,json,pathlib,struct
_LAYOUT=json.loads((pathlib.Path(__file__).resolve().parents[1]/"kernel/trace-layout.json").read_text())
FIELDS=_LAYOUT["fields"]
if _LAYOUT["entry_size"]!=240 or len(FIELDS)!=42:raise RuntimeError("unexpected scheduler trace layout")

def decode_choice_wire(event):
 if event.get("kind")!="choice_wire":return event
 if event.get("v")!=2 or type(event.get("wire_version")) is not int or event["wire_version"]!=1:raise ValueError("unsupported choice wire version")
 if type(event.get("cpu")) is not int or event["cpu"] not in (0,1):raise ValueError("invalid choice wire cpu")
 try:data=base64.b64decode(event["data"],validate=True)
 except (KeyError,TypeError,ValueError,binascii.Error) as exc:raise ValueError("invalid choice wire base64") from exc
 if len(data)!=248:raise ValueError("invalid choice wire length")
 result={"v":2,"run_id":event.get("run_id"),"source":"scheduler","seq":struct.unpack_from("<Q",data)[0],"kind":"scheduler_choice"}
 # Existing collector JSON renders all 32-bit payload words as signed int.
 for field in FIELDS:
  fmt="<Q" if field["size"]==8 and not field["signed"] else "<i" if field["size"]==4 else None
  if fmt is None:raise ValueError("unsupported trace field")
  value=struct.unpack_from(fmt,data,8+field["offset"])[0]
  result[field["name"]]=str(value) if field["size"]==8 else value
 if result["cpu"]!=event["cpu"]:raise ValueError("choice wire cpu mismatch")
 return result
