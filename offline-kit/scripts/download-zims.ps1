$bases=@('https://mirror.download.kiwix.org/','https://download.kiwix.org/')
$log='C:\OfflineKit\zim-download.log'
while(Get-CimInstance Win32_Process -Filter "Name='curl.exe'" | ? CommandLine -match '\\zim\\'){ Start-Sleep 30 }
$f=@('wikivoyage/wikivoyage_en_all_maxi_2026-09.zim','wikipedia/wikipedia_en_medicine_maxi_2026-10.zim','ifixit/ifixit_en_all_2025-12.zim',
'zimgit/zimgit-water_en_2024-08.zim','zimgit/zimgit-food-preparation_en_2025-04.zim','zimgit/zimgit-medicine_en_2024-08.zim','zimgit/zimgit-knots_en_2024-08.zim','zimgit/zimgit-post-disaster_en_2024-05.zim',
'other/zimgit-water_en_2024-08.zim','other/zimgit-food-preparation_en_2025-04.zim','other/zimgit-medicine_en_2024-08.zim','other/zimgit-knots_en_2024-08.zim','other/zimgit-post-disaster_en_2024-05.zim',
'stack_exchange/outdoors.stackexchange.com_en_all_2026-10.zim','stack_exchange/cooking.stackexchange.com_en_all_2026-10.zim','stack_exchange/sustainability.stackexchange.com_en_all_2026-10.zim',
'other/appropedia_en_all_maxi_2026-02.zim','stack_exchange/gardening.stackexchange.com_en_all_2026-10.zim','other/trueprepper.com_en_all_2026-05.zim','wikibooks/wikibooks_en_all_maxi_2026-10.zim',
'stack_exchange/electronics.stackexchange.com_en_all_2026-10.zim','wikipedia/wikipedia_en_all_nopic_2026-06.zim')
foreach($x in $f){ $n=Split-Path $x -Leaf
  if(Select-String -Path $log -SimpleMatch "DONE $n" -Quiet){ continue }
  # skip dirs where file doesn't exist (zimgit/ vs other/)
  & curl.exe -sIL --max-time 30 -o NUL -w "%{http_code}" "https://download.kiwix.org/zim/$x" | Set-Variable code
  if($code -ne '200'){ continue }
  if((Get-PSDrive C).Free -lt 25GB -and $n -like 'wikipedia_en_all*'){ "$(Get-Date) SKIP $n low space" | Add-Content $log; continue }
  for($i=0;$i -lt 200;$i++){ $b=$bases[$i % 2]; "$(Get-Date) start $n try $i via $b" | Add-Content $log
    & curl.exe -L -C - --connect-timeout 30 --speed-limit 20000 --speed-time 120 -sS -o "C:\OfflineKit\zim\$n" "${b}zim/$x" 2>>$log
    if($LASTEXITCODE -eq 0){ "$(Get-Date) DONE $n" | Add-Content $log; break }; Start-Sleep 20 } }
"$(Get-Date) ZIMALLDONE" | Add-Content $log
try{ & C:\OfflineKit\ShareKit\update-index.ps1 }catch{}
