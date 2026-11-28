"""Re-run the exact module selection in the uploaded CI configuration."""
import re
import subprocess
import sys
from .corpus import ROOT

if __name__=='__main__':
    config=(ROOT/'.github/workflows/agent-tests.yml').read_text()
    mods=re.findall(r'(?:tests|assessment\.tests|part5_assessment_adaptation\.tests)\.test_\w+',config)
    if not mods: raise SystemExit('No CI module names found')
    raise SystemExit(subprocess.call([sys.executable,'-m','unittest',*mods,'-v'],cwd=ROOT))
