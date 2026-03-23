document.addEventListener('DOMContentLoaded', function() {
    const menuBtn = document.getElementById('hamburger-btn');
    const menuDropdown = document.getElementById('hamburger-dropdown');
    const menuClose = document.getElementById('menu-close');
    if (menuBtn && menuDropdown) {
        menuBtn.addEventListener('click', function(e) {
            e.stopPropagation();
            menuDropdown.style.display = menuDropdown.style.display === 'none' ? 'block' : 'none';
        });
        if (menuClose) {
            menuClose.addEventListener('click', function() {
                menuDropdown.style.display = 'none';
            });
        }
        document.addEventListener('click', function(e) {
            if (!menuDropdown.contains(e.target) && e.target !== menuBtn) {
                menuDropdown.style.display = 'none';
            }
        });
    }

    const form = document.getElementById('predict-form');
    if (form) {
        form.addEventListener('submit', function() {
            const btn = document.getElementById('submit-btn');
            if (btn) {
                btn.textContent = 'Predicting... ⏳';
                btn.disabled = true;
                // Re-enable after 10 seconds as fallback
                setTimeout(() => {
                    btn.textContent = '⚡ Predict My Salary';
                    btn.disabled = false;
                }, 10000);
            }
        });
    }

    const assistantToggle = document.getElementById('assistant-toggle');
    const assistantWidget = document.getElementById('assistant-widget');
    const assistantForm = document.getElementById('assistant-form');
    const assistantInput = document.getElementById('assistant-input');
    const assistantMessages = document.getElementById('assistant-messages');
    const assistantClose = document.querySelector('.assistant-close');
    const assistantRefresh = document.querySelector('.assistant-refresh');
    const historyKey = 'salary_assistant_messages_v1';
    const roleKey = 'sp_user_role';
    const roleOptions = ['candidate', 'employer', 'interviewer', 'coach', 'mentor', 'others'];
    let selectedRole = localStorage.getItem(roleKey) || '';
    const starter = 'Hi. I am online 24/7. Ask about salary growth, skills, or interview prep.';

    function appendMessage(text, role) {
        if (!assistantMessages) return;
        const div = document.createElement('div');
        div.className = `assistant-bubble ${role}`;
        div.textContent = text;
        assistantMessages.appendChild(div);
        assistantMessages.scrollTop = assistantMessages.scrollHeight;
    }

    function saveHistory(messages) {
        try {
            localStorage.setItem(historyKey, JSON.stringify(messages.slice(-20)));
        } catch (e) {
            // Ignore storage errors.
        }
    }

    function loadHistory() {
        try {
            const raw = localStorage.getItem(historyKey);
            if (!raw) return [];
            const parsed = JSON.parse(raw);
            return Array.isArray(parsed) ? parsed : [];
        } catch (e) {
            return [];
        }
    }

    function resetAssistantChat() {
        if (!assistantMessages) return;
        assistantMessages.innerHTML = '';
        appendMessage(starter, 'bot');
        saveHistory([{ role: 'bot', text: starter }]);
    }

    async function askAssistant(messageText) {
        const response = await fetch('/api/v1/assistant', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ message: messageText, persona: selectedRole || 'candidate' })
        });
        const payload = await response.json();
        if (!response.ok || !payload.ok) {
            throw new Error((payload.error && payload.error.message) || 'Assistant unavailable');
        }
        return payload.data.reply;
    }

    if (assistantToggle && assistantWidget && assistantForm && assistantInput && assistantMessages) {
        const roleWrap = document.createElement('div');
        roleWrap.style.padding = '10px 10px 0 10px';
        roleWrap.innerHTML = `
            <label style="display:block;font-size:12px;color:#94a3b8;margin-bottom:6px;">Select role before chat</label>
            <select id="assistant-role" style="width:100%;padding:8px;border-radius:8px;background:#0b1220;color:#f8fafc;border:1px solid rgba(148,163,184,.35);">
                ${roleOptions.map(r => `<option value="${r}">${r.charAt(0).toUpperCase() + r.slice(1)}</option>`).join('')}
            </select>
        `;
        assistantWidget.insertBefore(roleWrap, assistantMessages);
        const assistantRole = roleWrap.querySelector('#assistant-role');
        if (assistantRole) {
            assistantRole.value = roleOptions.includes(selectedRole) ? selectedRole : 'candidate';
            selectedRole = assistantRole.value;
            localStorage.setItem(roleKey, selectedRole);
            assistantRole.addEventListener('change', function() {
                selectedRole = assistantRole.value;
                localStorage.setItem(roleKey, selectedRole);
            });
        }

        const existing = loadHistory();
        if (existing.length === 0) {
            appendMessage(starter, 'bot');
            saveHistory([{ role: 'bot', text: starter }]);
        } else {
            existing.forEach(msg => appendMessage(msg.text, msg.role));
        }

        assistantToggle.addEventListener('click', function() {
            assistantWidget.style.display = assistantWidget.style.display === 'none' ? 'block' : 'none';
        });

        if (assistantClose) {
            assistantClose.addEventListener('click', function() {
                assistantWidget.style.display = 'none';
            });
        }

        if (assistantRefresh) {
            assistantRefresh.addEventListener('click', function() {
                resetAssistantChat();
            });
        }

        assistantForm.addEventListener('submit', async function(e) {
            e.preventDefault();
            if (!selectedRole) {
                appendMessage('Please select your role first (Candidate, Employer, etc.).', 'bot');
                return;
            }
            const messageText = assistantInput.value.trim();
            if (!messageText) return;

            appendMessage(messageText, 'user');
            assistantInput.value = '';

            const history = loadHistory();
            history.push({ role: 'user', text: messageText });
            saveHistory(history);

            try {
                const reply = await askAssistant(messageText);
                appendMessage(reply, 'bot');
                const nextHistory = loadHistory();
                nextHistory.push({ role: 'bot', text: reply });
                saveHistory(nextHistory);
            } catch (err) {
                const fallback = 'Assistant is temporarily unavailable. Please try again.';
                appendMessage(fallback, 'bot');
            }
        });
    }
});
