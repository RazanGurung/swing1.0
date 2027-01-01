for lab,name in [('decision-evaluation','test_revisions'),('leverage-lab','test_evidence_eligibility')]:
 sp.run([sys.executable,'-IBS','-c',"import sys,unittest;sys.path[:0]=['.','tests'];unittest.main(module=None,argv=['test','-v','"+name+"'])"],cwd=src/lab,check=True)
