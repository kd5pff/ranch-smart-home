#pragma once
extern bool cameraOk;      // set in setup() from cameraBegin()
bool cameraBegin();        // init OV2640 (JPEG, PSRAM frame buffers)
void streamBegin();        // start MJPEG server: :STREAM_PORT/stream and /capture
