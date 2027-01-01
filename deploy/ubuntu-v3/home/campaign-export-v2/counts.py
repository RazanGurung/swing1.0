import subprocess,re
def counts(first,done):
 s=subprocess.run(['journalctl','--user','--no-pager','-o','cat','-u','history-discovery-v1.service'],capture_output=True,text=True,timeout=4,check=True).stdout
 starts=set(map(int,re.findall(r'^batch (\d+) ',s,re.M)))
 if first not in starts or len(starts)<done-1:return {}
 return dict(batches_failed=len(re.findall(r"^history-discovery-v1.service: Failed with result",s,re.M)),batches_deferred=len(re.findall(r"^DEFER heavy ",s,re.M)),progress_source="Committed files and recorded scheduled job attempts")
