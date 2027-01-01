sys.path.insert(0,str(base))
import paired_v1 as paired
print('paired replay',paired.run(ctl,A,F,src,base))
