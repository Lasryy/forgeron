import json, urllib.request
env = input("Environnement ? ")
try:
    data = urllib.request.urlopen(f"https://{env}.example.com/export").read()
    open("export.json", "w").write(data.decode())
except:
    pass
