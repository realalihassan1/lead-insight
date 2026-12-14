def select_top(leads,limit=10):
 seen=set(); x=[]
 for l in leads:
  e=(l.get('email') or '').lower().strip()
  if e and e not in seen and not l.get('email_sent') and l.get('email_status') in {'VALID','VERIFIED'} and l.get('lead_status') in {'QUALIFIED','READY'}: seen.add(e); x.append(l)
 return sorted(x,key=lambda z:z.get('lead_score',0),reverse=True)[:min(limit,100)]
