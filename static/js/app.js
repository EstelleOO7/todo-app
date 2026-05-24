/* =============================================
   TASKFLOW — Client-Side JavaScript
   PWA + Push Notifications + CRUD
   ============================================= */

// ── VAPID Public Key (injected via data attribute) ─────────────────────────
const VAPID_PUBLIC_KEY = document.body.dataset.vapidKey || '';

// ── Service Worker & Push Notification Registration ────────────────────────

let swRegistration = null;

async function initServiceWorker() {
  if (!('serviceWorker' in navigator)) return;

  try {
    swRegistration = await navigator.serviceWorker.register('/static/service-worker.js');
    console.log('Service Worker registered.');
    updateNotifyButton();
  } catch (err) {
    console.warn('SW registration failed:', err);
  }
}

function updateNotifyButton() {
  const btn = document.getElementById('notifyBtn');
  if (!btn) return;

  if (!('Notification' in window)) {
    btn.title = 'Notifications not supported';
    btn.classList.add('notify-btn--denied');
    return;
  }

  if (Notification.permission === 'granted') {
    btn.textContent = '🔔';
    btn.classList.add('notify-btn--active');
    btn.title = 'Notifications enabled — click to send test';
  } else if (Notification.permission === 'denied') {
    btn.textContent = '🔕';
    btn.classList.add('notify-btn--denied');
    btn.title = 'Notifications blocked — enable in browser settings';
  } else {
    btn.textContent = '🔔';
    btn.title = 'Click to enable notifications';
  }
}

async function toggleNotifications() {
  if (!('Notification' in window)) {
    showToast('Notifications not supported in this browser.', 'error');
    return;
  }

  if (Notification.permission === 'denied') {
    showToast('Notifications are blocked. Please enable them in your browser settings.', 'error');
    return;
  }

  if (Notification.permission === 'granted') {
    // Already enabled — send a test notification
    try {
      await fetch('/push/test', { method: 'POST' });
      showToast('Test notification sent! 🎉', 'success');
    } catch {
      showToast('Could not send test notification.', 'error');
    }
    return;
  }

  // Request permission and subscribe
  const permission = await Notification.requestPermission();
  updateNotifyButton();

  if (permission !== 'granted') {
    showToast('Notification permission denied.', 'error');
    return;
  }

  showToast('Notifications enabled! Subscribing...', 'info');
  await subscribeToNotifications();
}

async function subscribeToNotifications() {
  if (!swRegistration || !VAPID_PUBLIC_KEY) return;

  try {
    const existing = await swRegistration.pushManager.getSubscription();
    if (existing) {
      await saveSubscription(existing);
      return;
    }

    const subscription = await swRegistration.pushManager.subscribe({
      userVisibleOnly: true,
      applicationServerKey: urlBase64ToUint8Array(VAPID_PUBLIC_KEY),
    });

    await saveSubscription(subscription);
    showToast('Push notifications activated! 🎉', 'success');
  } catch (err) {
    console.error('Subscription failed:', err);
    showToast('Could not subscribe to notifications.', 'error');
  }
}

async function saveSubscription(subscription) {
  const data = subscription.toJSON();
  await fetch('/push/subscribe', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(data),
  });
}

/** Convert VAPID base64 key to Uint8Array for pushManager.subscribe() */
function urlBase64ToUint8Array(base64String) {
  const padding = '='.repeat((4 - (base64String.length % 4)) % 4);
  const base64 = (base64String + padding).replace(/-/g, '+').replace(/_/g, '/');
  const raw = atob(base64);
  return Uint8Array.from([...raw].map(c => c.charCodeAt(0)));
}

// Initialize SW on load
window.addEventListener('load', initServiceWorker);


// ═══════════════════════════════════════════════════════════════════════════════
// Modal Management
// ═══════════════════════════════════════════════════════════════════════════════

function openModal() {
  document.getElementById('modalTitle').textContent = 'New Task';
  document.getElementById('submitBtn').textContent = 'Create Task';
  document.getElementById('editingId').value = '';
  document.getElementById('todoForm').reset();
  document.getElementById('inputCategory').value = 'General';
  document.getElementById('inputPriority').value = 'medium';
  showModal();
}

function openEditModal(todo) {
  document.getElementById('modalTitle').textContent = 'Edit Task';
  document.getElementById('submitBtn').textContent = 'Save Changes';
  document.getElementById('editingId').value = todo.id;
  document.getElementById('inputTitle').value = todo.title;
  document.getElementById('inputDesc').value = todo.description || '';
  document.getElementById('inputPriority').value = todo.priority;
  document.getElementById('inputCategory').value = todo.category || 'General';
  document.getElementById('inputDueDate').value = todo.due_date || '';
  showModal();
}

function showModal() {
  document.getElementById('modalOverlay').classList.add('active');
  setTimeout(() => document.getElementById('inputTitle').focus(), 100);
  document.body.style.overflow = 'hidden';
}

function closeModal() {
  document.getElementById('modalOverlay').classList.remove('active');
  document.body.style.overflow = '';
}

function closeModalOnOverlay(e) {
  if (e.target === document.getElementById('modalOverlay')) closeModal();
}

document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape') closeModal();
});


// ═══════════════════════════════════════════════════════════════════════════════
// Form Submission
// ═══════════════════════════════════════════════════════════════════════════════

async function submitForm(e) {
  e.preventDefault();

  const id = document.getElementById('editingId').value;
  const payload = {
    title: document.getElementById('inputTitle').value.trim(),
    description: document.getElementById('inputDesc').value.trim(),
    priority: document.getElementById('inputPriority').value,
    category: document.getElementById('inputCategory').value.trim() || 'General',
    due_date: document.getElementById('inputDueDate').value || null,
  };

  if (!payload.title) {
    showToast('Title is required.', 'error');
    document.getElementById('inputTitle').focus();
    return;
  }

  const submitBtn = document.getElementById('submitBtn');
  submitBtn.disabled = true;
  submitBtn.textContent = id ? 'Saving...' : 'Creating...';

  try {
    const url = id ? `/todos/${id}` : '/todos';
    const method = id ? 'PUT' : 'POST';

    const res = await fetch(url, {
      method,
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });

    if (!res.ok) {
      const err = await res.json();
      throw new Error(err.error || 'Something went wrong');
    }

    closeModal();
    showToast(id ? 'Task updated!' : 'Task created!', 'success');
    setTimeout(() => window.location.reload(), 400);
  } catch (err) {
    showToast(err.message, 'error');
    submitBtn.disabled = false;
    submitBtn.textContent = id ? 'Save Changes' : 'Create Task';
  }
}


// ═══════════════════════════════════════════════════════════════════════════════
// Toggle Complete
// ═══════════════════════════════════════════════════════════════════════════════

async function toggleTodo(id) {
  try {
    const res = await fetch(`/todos/${id}/toggle`, { method: 'PATCH' });
    if (!res.ok) throw new Error('Failed to update');

    const todo = await res.json();
    const card = document.getElementById(`todo-${id}`);
    const checkBtn = document.getElementById(`check-${id}`);

    if (todo.completed) {
      card.classList.add('todo-card--completed');
      checkBtn.classList.add('check-btn--done');
      checkBtn.textContent = '✓';
      checkBtn.title = 'Mark incomplete';
    } else {
      card.classList.remove('todo-card--completed');
      checkBtn.classList.remove('check-btn--done');
      checkBtn.textContent = '';
      checkBtn.title = 'Mark complete';
    }
  } catch {
    showToast('Failed to update task.', 'error');
  }
}


// ═══════════════════════════════════════════════════════════════════════════════
// Delete
// ═══════════════════════════════════════════════════════════════════════════════

async function deleteTodo(id) {
  const card = document.getElementById(`todo-${id}`);
  const title = card.querySelector('.todo-title')?.textContent || 'this task';

  if (!confirm(`Delete "${title}"?`)) return;

  try {
    const res = await fetch(`/todos/${id}`, { method: 'DELETE' });
    if (!res.ok) throw new Error('Failed to delete');

    card.style.transition = 'all 0.3s ease';
    card.style.opacity = '0';
    card.style.transform = 'translateX(30px)';
    setTimeout(() => {
      card.remove();
      showToast('Task deleted.', 'info');
      const list = document.getElementById('todoList');
      if (list && !list.children.length) window.location.reload();
    }, 300);
  } catch {
    showToast('Failed to delete task.', 'error');
  }
}


// ═══════════════════════════════════════════════════════════════════════════════
// Clear Completed
// ═══════════════════════════════════════════════════════════════════════════════

async function clearCompleted() {
  if (!confirm('Remove all completed tasks?')) return;

  try {
    const res = await fetch('/todos/clear-completed', { method: 'DELETE' });
    if (!res.ok) throw new Error();
    showToast('Completed tasks cleared!', 'success');
    setTimeout(() => window.location.reload(), 400);
  } catch {
    showToast('Failed to clear tasks.', 'error');
  }
}


// ═══════════════════════════════════════════════════════════════════════════════
// Live Search
// ═══════════════════════════════════════════════════════════════════════════════

const searchInput = document.getElementById('searchInput');
let searchTimer;

if (searchInput) {
  searchInput.addEventListener('input', () => {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(() => {
      document.getElementById('filterForm').submit();
    }, 400);
  });
}


// ═══════════════════════════════════════════════════════════════════════════════
// Toast Notifications
// ═══════════════════════════════════════════════════════════════════════════════

function showToast(message, type = 'info') {
  const container = document.getElementById('toastContainer');
  const toast = document.createElement('div');
  toast.className = `toast toast--${type}`;
  toast.textContent = message;
  container.appendChild(toast);

  requestAnimationFrame(() => {
    requestAnimationFrame(() => toast.classList.add('show'));
  });

  setTimeout(() => {
    toast.classList.remove('show');
    setTimeout(() => toast.remove(), 300);
  }, 3500);
}
