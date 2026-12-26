import sys,os,time,shutil
import test_torrent as tt, torrent, torrent_proses as tp
print(torrent.install()); torrent.CLIENT.shutdown()
sys.path.insert(0,torrent._folder())
import libtorrent as lt
print([ (i['name'],i['interface_address']) if isinstance(i,dict) else i for i in lt.session().enum_net_interfaces()] if hasattr(lt.session,'enum_net_interfaces') else '')
web=tt.TMP+"/bagi"; os.makedirs(web); open(web+"/film.mkv","wb").write(os.urandom(3000000))
lib=tt.TMP+"/lib"; shutil.copytree(torrent._folder(),lib)
tt.SEED=tt.SEED.replace("sys.stdin.read()","""
import threading
threading.Thread(target=sys.stdin.read,daemon=True).start()
t0=time.time(); s.apply_settings({"alert_mask":0x7fffffff})
f=open(os.path.join(sys.argv[5],"log.txt"),"w",encoding="utf-8")
while True:
    for a in s.pop_alerts():
        if "dht" not in type(a).__name__: f.write("%.2f %s %s\\n"%(time.time()-t0,type(a).__name__,a.message()[:250]))
    f.flush(); time.sleep(.1)
""")
out=tt.TMP+"/torrent"; p=tt.share(web,out,lib); print("port",tt.Tracker.port)
c=tp.Core(lt,lambda **k:print("KABAR",k))
c.s.apply_settings({"alert_mask":0x7fffffff})
c.read({"cmd":"baca","id":"a","source":out+"/film.mkv.torrent","out":tt.TMP+"/isi"})
c.start({"cmd":"unduh","id":"b","resume":tt.TMP+"/isi","out":tt.TMP+"/l","save":tt.TMP+"/s","files":[0]})
t0=time.time(); n=0
while time.time()-t0<25:
    for a in c.s.pop_alerts():
        k=type(a).__name__
        if "dht" in k or "REQUEST" in a.message() and "peer_log" in k: continue
        n+=1
        if n<150: print("%.2f %s %s"%(time.time()-t0,k,a.message()[:250]))
    time.sleep(.1)
print("STATUS",c.jobs["b"].handle.status().total_wanted_done)
print("===== SEED"); print("".join(open(out+"/log.txt",encoding="utf-8").readlines()[:120]))
sys.stdout.flush(); p.kill(); os._exit(0)
