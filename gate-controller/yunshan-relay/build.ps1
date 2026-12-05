# Compile only (no upload). Run from gate-controller/yunshan-relay on the build PC.
$cli  = "tools\arduino-cli\arduino-cli.exe"
$fqbn = "esp8266:esp8266:generic:eesz=4M2M,ResetMethod=ck,FlashMode=dout,led=2"
& $cli compile --fqbn $fqbn --output-dir "$PSScriptRoot\build" "$PSScriptRoot\gate_controller"
