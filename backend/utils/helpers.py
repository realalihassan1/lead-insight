from datetime import datetime,timezone
def now_iso(): return datetime.now(timezone.utc).isoformat(timespec='seconds')
def campaign_id(): return 'CAMPAIGN-'+datetime.now().strftime('%Y%m%d-%H%M%S')
