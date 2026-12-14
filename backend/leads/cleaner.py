def deduplicate(leads):
 seen=set(); out=[]
 for x in leads:
  k=(x.get('website') or x.get('email') or x.get('phone') or x.get('business_name') or '').strip().lower().rstrip('/')
  if k and k not in seen: seen.add(k); out.append(x)
 return out
