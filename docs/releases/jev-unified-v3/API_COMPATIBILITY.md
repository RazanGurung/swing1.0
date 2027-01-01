# API compatibility

Go routes, authentication and the PEZ token behaviour are unchanged; `deploy/releases/route-inventory-v3.json` is the route inventory and v1/v2 inventories stay for rollback. All research endpoints are read-only `GET`. The dashboard and the Go server are activated and rolled back as one compatible pair. Compatibility with the running V2 binary (`493692d`) was not tested. Port 5001 is kept; port 5002 stays retired.
