/* =============================================
   TaskFlow Service Worker
   Handles Web Push Notifications
   ============================================= */

const CACHE_NAME = 'taskflow-v1';

// ── Install & Activate ─────────────────────────────────────────────────────

self.addEventListener('install', (event) => {
  self.skipWaiting();
});

self.addEventListener('activate', (event) => {
  event.waitUntil(clients.claim());
});

// ── Push Event: Show Notification ─────────────────────────────────────────

self.addEventListener('push', (event) => {
  if (!event.data) return;

  let data;
  try {
    data = event.data.json();
  } catch {
    data = {
      title: 'TaskFlow',
      body: event.data.text(),
      url: '/',
    };
  }

  const options = {
    body: data.body || '',
    icon: data.icon || '/static/icons/icon-192.png',
    badge: data.badge || '/static/icons/icon-192.png',
    data: { url: data.url || '/' },
    vibrate: [200, 100, 200],
    requireInteraction: false,
    actions: [
      { action: 'open', title: '📋 Open App' },
      { action: 'dismiss', title: '✕ Dismiss' },
    ],
    tag: 'taskflow-notification',      // replaces previous notifications of same type
    renotify: true,
  };

  event.waitUntil(
    self.registration.showNotification(data.title || 'TaskFlow', options)
  );
});

// ── Notification Click: Open App ───────────────────────────────────────────

self.addEventListener('notificationclick', (event) => {
  event.notification.close();

  if (event.action === 'dismiss') return;

  const url = event.notification.data?.url || '/';

  event.waitUntil(
    clients.matchAll({ type: 'window', includeUncontrolled: true }).then((windowClients) => {
      // Focus existing window if open
      for (const client of windowClients) {
        if (client.url.includes(self.location.origin) && 'focus' in client) {
          client.navigate(url);
          return client.focus();
        }
      }
      // Otherwise open a new window
      if (clients.openWindow) {
        return clients.openWindow(url);
      }
    })
  );
});
