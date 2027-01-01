set -eu
exec /usr/bin/setpriv --no-new-privs --landlock-access fs \
 --landlock-rule path-beneath:read-file,read-dir,execute:/usr \
 --landlock-rule path-beneath:read-file,read-dir:/etc \
 --landlock-rule path-beneath:read-file,read-dir:/run/systemd/resolve \
 --landlock-rule path-beneath:read-file:/dev/null \
 --landlock-rule path-beneath:read-file,read-dir:$HOME/paper-feed/state \
 --landlock-rule path-beneath:read-file,read-dir:$HOME/mark-recovery \
 --landlock-rule path-beneath:read-file,read-dir,write-file,make-reg,remove-file,truncate,refer:$HOME/mark-recovery/state \
 /usr/bin/python3 -IBS "$HOME/mark-recovery/watch.py" "$@"
