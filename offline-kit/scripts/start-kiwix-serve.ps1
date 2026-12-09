# Serves every complete ZIM in zim\ on loopback only (127.0.0.1:8090).
# Previous version (served only DONE-logged ZIMs on all addresses): start-kiwix-serve.ps1.bak-20261107
$z = Get-ChildItem C:\OfflineKit\zim -Filter *.zim -File | ? { $_.Name -like '*.zim' -and $_.Length -gt 1MB } | % FullName
if($z){ & 'C:\OfflineKit\kiwix-tools\kiwix-serve.exe' --port 8090 --address 127.0.0.1 $z *>> C:\OfflineKit\kiwix-serve.log }
