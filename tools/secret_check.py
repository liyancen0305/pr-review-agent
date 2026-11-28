"""Check staged bytes without ever printing a matching value."""

import re
import subprocess
import sys

PATTERNS = [
    rb"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----",
    rb"gh[pousr]_[A-Za-z0-9]{30,}",
    rb"github_pat_[A-Za-z0-9_]{50,}",
    rb"AKIA[0-9A-Z]{16}",
    rb"(?im)^(?:CLOUDFLARE_API_TOKEN|GITHUB_WEBHOOK_SECRET|STOP_TOKEN)[ \t]*=[ \t]*\S+",
]
bad = []
paths = subprocess.check_output(
    ["git", "diff", "--cached", "--name-only", "--diff-filter=ACMR", "-z"]
)
for raw in paths.split(b"\0"):
    if not raw:
        continue
    path = raw.decode()
    content = subprocess.check_output(["git", "show", ":" + path])
    if any(re.search(pattern, content) for pattern in PATTERNS):
        bad.append(path)
if bad:
    print("Potential secret in staged paths: " + ", ".join(bad))
    sys.exit(1)
print("Staged secret-pattern scan passed (not a guarantee against all secret formats).")
