/**
 * StockFlow Offline Store & Synchronization Manager
 *
 * Implements IndexedDB persistence for offline order capture:
 * - pending_orders: saves orders created while offline with client_uuid
 * - cached_catalog: caches customers, product catalog, and prices for offline browsing
 * - sync manager: automatically posts pending orders one by one to /api/orders/sync/
 * - connection monitor: provides online/offline/syncing status and pending count
 */

(function (window) {
  'use strict';

  const DB_NAME = 'StockFlowOfflineDB';
  const DB_VERSION = 1;
  const STORE_PENDING = 'pending_orders';
  const STORE_CACHE = 'cached_catalog';

  let dbPromise = null;

  function openDatabase() {
    if (dbPromise) return dbPromise;

    dbPromise = new Promise((resolve, reject) => {
      if (!window.indexedDB) {
        console.warn('[OfflineStore] IndexedDB not supported in this browser.');
        return resolve(null);
      }

      const request = indexedDB.open(DB_NAME, DB_VERSION);

      request.onupgradeneeded = (event) => {
        const db = event.target.result;

        // Pending orders store keyed by client_uuid
        if (!db.objectStoreNames.contains(STORE_PENDING)) {
          const orderStore = db.createObjectStore(STORE_PENDING, { keyPath: 'client_uuid' });
          orderStore.createIndex('status', 'status', { unique: false });
          orderStore.createIndex('created_at', 'created_at', { unique: false });
        }

        // Cached catalog store for offline entry
        if (!db.objectStoreNames.contains(STORE_CACHE)) {
          db.createObjectStore(STORE_CACHE, { keyPath: 'key' });
        }
      };

      request.onsuccess = (event) => resolve(event.target.result);
      request.onerror = (event) => {
        console.error('[OfflineStore] Failed to open IndexedDB:', event.target.error);
        reject(event.target.error);
      };
    });

    return dbPromise;
  }

  function getCsrfToken() {
    const cookie = document.cookie.split('; ').find((row) => row.startsWith('csrftoken='));
    if (cookie) return cookie.split('=')[1];
    const metaToken = document.querySelector('input[name="csrfmiddlewaretoken"]');
    return metaToken ? metaToken.value : '';
  }

  const OfflineStore = {
    /**
     * Save an order to IndexedDB when offline or submit fails
     */
    async savePendingOrder(order) {
      const db = await openDatabase();
      if (!db) return false;

      return new Promise((resolve, reject) => {
        const tx = db.transaction([STORE_PENDING], 'readwrite');
        const store = tx.objectStore(STORE_PENDING);

        const record = {
          client_uuid: order.client_uuid || (crypto.randomUUID ? crypto.randomUUID() : 'uuid-' + Date.now()),
          customer_id: order.customer_id,
          customer_name: order.customer_name || '',
          customer_city: order.customer_city || '',
          customer_state: order.customer_state || '',
          remarks: order.remarks || '',
          lines: order.lines || [],
          total_amount: order.total_amount || '0.00',
          total_packets: order.total_packets || 0,
          created_at: order.created_at || new Date().toISOString(),
          status: 'pending', // 'pending' | 'failed'
          last_error: null,
          attempts: 0
        };

        const req = store.put(record);
        req.onsuccess = () => {
          OfflineStore.notifyPendingCountChanged();
          resolve(record);
        };
        req.onerror = () => reject(req.error);
      });
    },

    /**
     * Retrieve all pending orders awaiting sync
     */
    async getPendingOrders() {
      const db = await openDatabase();
      if (!db) return [];

      return new Promise((resolve, reject) => {
        const tx = db.transaction([STORE_PENDING], 'readonly');
        const store = tx.objectStore(STORE_PENDING);
        const req = store.getAll();
        req.onsuccess = () => resolve(req.result || []);
        req.onerror = () => reject(req.error);
      });
    },

    /**
     * Get count of pending orders
     */
    async getPendingCount() {
      const db = await openDatabase();
      if (!db) return 0;

      return new Promise((resolve, reject) => {
        const tx = db.transaction([STORE_PENDING], 'readonly');
        const store = tx.objectStore(STORE_PENDING);
        const req = store.count();
        req.onsuccess = () => resolve(req.result || 0);
        req.onerror = () => reject(req.error);
      });
    },

    /**
     * Delete an order from queue after successful sync
     */
    async deletePendingOrder(client_uuid) {
      const db = await openDatabase();
      if (!db) return false;

      return new Promise((resolve, reject) => {
        const tx = db.transaction([STORE_PENDING], 'readwrite');
        const store = tx.objectStore(STORE_PENDING);
        const req = store.delete(client_uuid);
        req.onsuccess = () => {
          OfflineStore.notifyPendingCountChanged();
          resolve(true);
        };
        req.onerror = () => reject(req.error);
      });
    },

    /**
     * Mark an order as failed with error details for retry
     */
    async markOrderFailed(client_uuid, errorMessage) {
      const db = await openDatabase();
      if (!db) return false;

      return new Promise((resolve, reject) => {
        const tx = db.transaction([STORE_PENDING], 'readwrite');
        const store = tx.objectStore(STORE_PENDING);
        const getReq = store.get(client_uuid);

        getReq.onsuccess = () => {
          const record = getReq.result;
          if (record) {
            record.status = 'failed';
            record.last_error = errorMessage || 'Sync failed';
            record.attempts = (record.attempts || 0) + 1;
            store.put(record);
          }
          OfflineStore.notifyPendingCountChanged();
          resolve(true);
        };
        getReq.onerror = () => reject(getReq.error);
      });
    },

    /**
     * Cache customers, product catalog, and price list for offline order capture
     */
    async cacheCatalogData(data) {
      const db = await openDatabase();
      if (!db) return false;

      return new Promise((resolve, reject) => {
        const tx = db.transaction([STORE_CACHE], 'readwrite');
        const store = tx.objectStore(STORE_CACHE);

        if (data.customers) {
          store.put({ key: 'customers', value: data.customers, updated_at: Date.now() });
        }
        if (data.catalog) {
          store.put({ key: 'catalog', value: data.catalog, updated_at: Date.now() });
        }
        if (data.customer_prices) {
          store.put({ key: 'customer_prices', value: data.customer_prices, updated_at: Date.now() });
        }

        tx.oncomplete = () => resolve(true);
        tx.onerror = () => reject(tx.error);
      });
    },

    /**
     * Retrieve cached catalog data
     */
    async getCachedCatalogData() {
      const db = await openDatabase();
      if (!db) return null;

      return new Promise((resolve, reject) => {
        const tx = db.transaction([STORE_CACHE], 'readonly');
        const store = tx.objectStore(STORE_CACHE);
        const req = store.getAll();

        req.onsuccess = () => {
          const result = {};
          (req.result || []).forEach((item) => {
            result[item.key] = item.value;
          });
          resolve(result);
        };
        req.onerror = () => reject(req.error);
      });
    },

    /**
     * Broadcast pending count changed event
     */
    async notifyPendingCountChanged() {
      const count = await OfflineStore.getPendingCount();
      window.dispatchEvent(new CustomEvent('pending-orders-count-changed', { detail: { count } }));
    },

    /**
     * Post each pending order to /api/orders/sync/ one by one
     */
    async syncPendingOrders() {
      if (!navigator.onLine) {
        console.log('[OfflineStore] Device offline, skipping sync.');
        return { success: false, reason: 'offline' };
      }

      const pending = await OfflineStore.getPendingOrders();
      if (!pending || pending.length === 0) {
        return { success: true, count: 0 };
      }

      window.dispatchEvent(new CustomEvent('connection-status-changed', { detail: { status: 'syncing' } }));
      console.log(`[OfflineStore] Syncing ${pending.length} pending orders to /api/orders/sync/...`);

      let successCount = 0;
      let failureCount = 0;
      const results = [];

      for (const order of pending) {
        try {
          const response = await fetch('/api/orders/sync/', {
            method: 'POST',
            headers: {
              'Content-Type': 'application/json',
              'X-CSRFToken': getCsrfToken(),
            },
            body: JSON.stringify({
              client_uuid: order.client_uuid,
              customer_id: order.customer_id,
              remarks: order.remarks,
              lines: order.lines,
              created_at: order.created_at,
            }),
          });

          let data;
          try {
            data = await response.json();
          } catch (e) {
            data = { success: false, error: 'Non-JSON server response' };
          }

          if (response.ok && data.success) {
            // Remove from queue ONLY after success
            await OfflineStore.deletePendingOrder(order.client_uuid);
            successCount++;
            results.push({ client_uuid: order.client_uuid, success: true, result: data });
            window.dispatchEvent(new CustomEvent('order-synced', { detail: { order, result: data } }));
          } else {
            // Failure: mark with error details and keep in queue for retry
            const errorMsg = data.error || `HTTP ${response.status} sync error`;
            await OfflineStore.markOrderFailed(order.client_uuid, errorMsg);
            failureCount++;
            results.push({ client_uuid: order.client_uuid, success: false, error: errorMsg });
            window.dispatchEvent(new CustomEvent('order-sync-failed', { detail: { order, error: errorMsg } }));
          }
        } catch (netErr) {
          console.warn('[OfflineStore] Network dropped during sync of order:', order.client_uuid, netErr);
          await OfflineStore.markOrderFailed(order.client_uuid, 'Network connection dropped');
          failureCount++;
          break; // Stop further requests if network is down
        }
      }

      const newStatus = navigator.onLine ? 'online' : 'offline';
      window.dispatchEvent(new CustomEvent('connection-status-changed', { detail: { status: newStatus } }));
      OfflineStore.notifyPendingCountChanged();

      return {
        success: failureCount === 0,
        synced: successCount,
        failed: failureCount,
        results,
      };
    }
  };

  // Expose to window
  window.OfflineStore = OfflineStore;

  // Global listeners for automated synchronization
  window.addEventListener('online', () => {
    console.log('[OfflineStore] Network restored. Triggering automatic sync...');
    window.dispatchEvent(new CustomEvent('connection-status-changed', { detail: { status: 'online' } }));
    OfflineStore.syncPendingOrders();
  });

  window.addEventListener('offline', () => {
    console.log('[OfflineStore] Network lost. Switching to offline mode.');
    window.dispatchEvent(new CustomEvent('connection-status-changed', { detail: { status: 'offline' } }));
  });

  // Listen for background sync triggers from Service Worker
  if ('serviceWorker' in navigator) {
    navigator.serviceWorker.addEventListener('message', (event) => {
      if (event.data && event.data.type === 'TRIGGER_SYNC') {
        console.log('[OfflineStore] Received TRIGGER_SYNC from Service Worker.');
        OfflineStore.syncPendingOrders();
      }
    });
  }

  // Pre-load pending count on page load
  window.addEventListener('DOMContentLoaded', () => {
    OfflineStore.notifyPendingCountChanged();
  });

})(window);

/**
 * Alpine.js component for the top bar connection indicator and manual sync button
 */
function connectionMonitor() {
  return {
    status: navigator.onLine ? 'online' : 'offline',
    pendingCount: 0,

    init() {
      // Initialize pending count from IndexedDB
      if (window.OfflineStore) {
        OfflineStore.getPendingCount().then((count) => {
          this.pendingCount = count;
        });
      }

      window.addEventListener('connection-status-changed', (e) => {
        if (e.detail && e.detail.status) {
          this.status = e.detail.status;
        }
      });

      window.addEventListener('pending-orders-count-changed', (e) => {
        if (e.detail && typeof e.detail.count === 'number') {
          this.pendingCount = e.detail.count;
        }
      });

      window.addEventListener('online', () => {
        this.status = 'online';
      });

      window.addEventListener('offline', () => {
        this.status = 'offline';
      });
    },

    statusText() {
      if (this.status === 'syncing') return 'Syncing...';
      if (this.status === 'offline') return 'Offline';
      return 'Online';
    },

    async syncNow() {
      if (this.status === 'syncing') return;
      if (window.OfflineStore) {
        this.status = 'syncing';
        const res = await OfflineStore.syncPendingOrders();
        this.status = navigator.onLine ? 'online' : 'offline';
        if (res && res.synced > 0) {
          console.log(`[ConnectionMonitor] Synced ${res.synced} orders.`);
        }
      }
    }
  };
}
