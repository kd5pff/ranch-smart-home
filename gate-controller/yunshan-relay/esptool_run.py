import sys, os
t = r'AppData\Local\Arduino15\packages\esp8266\hardware\esp8266\3.1.2\tools'
sys.path.insert(0, os.path.join(t, 'pyserial'))
sys.path.insert(0, os.path.join(t, 'esptool'))
import esptool
esptool.main(sys.argv[1:])
