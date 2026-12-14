import re
R=re.compile(r'^[^@\s]+@[^@\s]+\.[^@\s]+$')
def validate(email): return 'UNKNOWN' if not email else ('VALID' if R.match(email.strip()) else 'INVALID')
