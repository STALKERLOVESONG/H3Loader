package io.github.stalkerlovesong.h3loader.app;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Intent;
import android.os.IBinder;

/** Tells Android that a job is running, so that it doesn't freeze this app while the game is in front. */
public final class WorkService extends Service {
    private static WorkService running;

    /** The job is over. Android wants startForeground() even when that was quick, so it may only stop after it. */
    static void done() {
        if (running != null) running.stopSelf();
        running = null;
    }

    @Override
    public int onStartCommand(Intent intent, int flags, int id) {
        getSystemService(NotificationManager.class).createNotificationChannel(
                new NotificationChannel("work", "Running", NotificationManager.IMPORTANCE_LOW));
        PendingIntent open = PendingIntent.getActivity(this, 0, new Intent(this, MainActivity.class), PendingIntent.FLAG_IMMUTABLE);
        startForeground(1, new Notification.Builder(this, "work").setSmallIcon(android.R.drawable.stat_sys_download)
                .setContentTitle("H3Loader is working").setContentText("Leave the headset on.").setContentIntent(open).build());
        running = this;
        if (!Work.get(this).busy) done();
        return START_NOT_STICKY;
    }

    @Override
    public IBinder onBind(Intent intent) {
        return null;
    }
}
