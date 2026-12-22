import sys,time; sys.path.insert(0,'scripts')
from fetch_trends import *
t=Trends()
for p in ["all",269,270,"today 5-y",1826,1850,1889,1900]:
    tf=timeframe(p)
    try:
        d,v=t.series(["/g/11ql5hxwx3"],"US",tf); print("PROBE",p,tf,len(d),step(d),d[0],d[-1],flush=True)
    except Exception as e: print("PROBE",p,"ERR",e,flush=True)
    time.sleep(10)
