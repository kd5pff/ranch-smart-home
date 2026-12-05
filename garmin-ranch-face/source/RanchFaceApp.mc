// Ranch watch face for fēnix 5.
// This class is the process entry for both the face and the 32 KB
// background service, so it stays tiny: no drawing, no view types
// (referencing the view from a :background method can pull it into
// the background memory budget).

import Toybox.Application;
import Toybox.Application.Properties;
import Toybox.Application.Storage;
import Toybox.Background;
import Toybox.Lang;
import Toybox.System;
import Toybox.Time;
import Toybox.WatchUi;

(:background)
class RanchFaceApp extends Application.AppBase {

    function initialize() {
        AppBase.initialize();
    }

    function onStart(state as Dictionary?) as Void {
        // Repair a stale empty aioKey left by the first sideload, and
        // drop a stored "nokey" error so the face can fetch again.
        overwriteStaleKey();
        clearStaleNoKey();
    }

    function onStop(state as Dictionary?) as Void {
    }

    function getInitialView() as [Views] or [Views, InputDelegates] {
        return [new RanchFaceView()];
    }

    (:background)
    function getServiceDelegate() as [System.ServiceDelegate] {
        return [new RanchFaceService()];
    }

    // Runs in the foreground when a background request finishes.
    function onBackgroundData(data) as Void {
        if (data != null) {
            Storage.setValue("ranch", data);
        }
        WatchUi.requestUpdate();
    }

    function onSettingsChanged() as Void {
        WatchUi.requestUpdate();
    }

    function overwriteStaleKey() as Void {
        if (AioSecrets.KEY.length() == 0) {
            return;
        }
        try {
            Properties.setValue("aioKey", AioSecrets.KEY);
            Properties.setValue("aioUser", AioSecrets.USER);
        } catch (e) {
        }
    }

    function clearStaleNoKey() as Void {
        var data = Storage.getValue("ranch");
        if (data instanceof Dictionary) {
            var err = (data as Dictionary).get("err");
            if (err != null && err.toString().equals("nokey")) {
                Storage.deleteValue("ranch");
            }
        }
    }
}
