import json,zlib
SLIP=.0001
def quote(db,c,n):
    row=db.execute('select t,seen,bid,ask,depth from books where coin=? and bucket>=? and bucket<=? order by bucket desc limit 1',(c,(n-90000)//5000,n//5000)).fetchone()
    if not row:return
    t,s,b,a,d=row
    b,a=float(b),float(a)
    if not (n-90000<=t<=s<=n and s-t<=15000 and 0<b<a<=b*1.002):return
    sides=json.loads(zlib.decompress(d,-15))
    if any(float(x[0]['px'])!=p or float(x[0]['sz'])*p<600 for x,p in zip(sides,(b,a),strict=True)):return
    return dict(source=t,seen=s,bid=b,ask=a,capacity=min(float(x[0]['sz']) for x in sides))

def fill(q,side):
    return q['ask']*(1+SLIP) if side==1 else q['bid']*(1-SLIP)
