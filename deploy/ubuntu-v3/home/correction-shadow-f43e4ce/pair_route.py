# Only divert supported questions on the private tick. All other scans keep the original executor.
sys.path.insert(0,str(base))
import paired_v1 as paired
def routed_tick():
 if owner()!='LEGACY_PRIVATE':return ctl.tick()
 original=A.published_questions
 def remaining(paths):
  qs,status=original(paths)
  return [q for q in qs if not paired.handles(q)],status
 A.published_questions=remaining
 try:
  return ctl.tick()
 finally:
  A.published_questions=original
