from utils.helpers import now_iso
def normalize(x,source=''):
 x=dict(x); x.setdefault('source',source); x.setdefault('email_status','UNKNOWN'); x.setdefault('lead_status','NEW'); x.setdefault('email_sent',0); x.setdefault('lead_score',0); x.setdefault('created_at',now_iso()); x.setdefault('updated_at',x['created_at']); return x
