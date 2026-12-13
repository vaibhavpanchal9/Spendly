/* RupeeFlow — Personal Money OS: the app page.
   Same tabs, layout and behaviour as rupeeflow_personal_money_os.html. The one
   difference is where data lives: instead of localStorage, every change is saved
   through the JSON API (/api/...) into the app's SQLite database. */
(function () {
    'use strict';

    const RF = window.RF;
    const boot = RF && RF.readJSON('app-data');
    if (!boot) return;

    let state = boot.state; // { income: {salary, support}, emiActive, buckets[], expenses[], goals[] }
    const SCALER = boot.scaler; // slider min / max and starting salary
    let currentTab = 'dashboard';
    let doughnutChart = null;
    let projectionChart = null;

    const $ = (id) => document.getElementById(id);
    const { formatINR, escapeHtml, showToast } = RF;

    const CARD_SURFACE = '#0e1528'; // card background, used as the gap between chart segments
    const SLICE_COLORS = {
        invest: '#10b981',
        goals: '#a855f7',
        emiActive: '#e11d48',
        emiSwept: '#0ea5e9',
        daily: '#d97706',
    };
    const CATEGORY_BADGES = {
        Investment: 'badge--emerald',
        Safety: 'badge--sky',
        Goals: 'badge--purple',
        'Debt/Buffer': 'badge--rose',
        Expenses: 'badge--amber',
    };

    // ==================== HELPERS ====================

    // Today's date in your own time zone (toISOString() would give the UTC date,
    // which is still yesterday in India before 5:30 am).
    function todayISO() {
        const d = new Date();
        return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
    }

    // Only this month's expenses count against this month's living budget.
    function monthSpent() {
        const month = todayISO().slice(0, 7);
        return state.expenses.filter((e) => e.date.slice(0, 7) === month).reduce((s, e) => s + e.amount, 0);
    }

    // Totals by category, so EMI and daily-spend figures don't depend on bucket ids.
    const sumOf = (...categories) =>
        state.buckets.filter((b) => categories.includes(b.category)).reduce((s, b) => s + b.amount, 0);
    const amountOf = (id) => (state.buckets.find((b) => b.id === id) || { amount: 0 }).amount;
    const toAmount = (val) => Math.max(0, Math.round(Number(val) || 0));

    function sortExpenses() {
        state.expenses.sort((a, b) => (a.date === b.date ? b.id - a.id : a.date < b.date ? 1 : -1));
    }

    // ==================== SAVING THE PLAN ====================
    // Income, bucket amounts and the EMI toggle save shortly after you stop typing
    // or dragging, one save at a time so an older save never lands after a newer one.

    let planTimer = null;
    let planDirty = false;
    let planQueue = Promise.resolve();
    let lastSaveError = 0;

    const planPayload = () => ({
        income: { salary: state.income.salary, support: state.income.support },
        emiActive: state.emiActive,
        buckets: state.buckets.map((b) => ({ id: b.id, amount: b.amount })),
    });

    function savePlanSoon() {
        planDirty = true;
        clearTimeout(planTimer);
        planTimer = setTimeout(savePlanNow, 400);
    }

    function savePlanNow() {
        clearTimeout(planTimer);
        planQueue = planQueue.then(async () => {
            if (!planDirty) return;
            planDirty = false;
            try {
                await RF.api('PUT', '/api/plan', planPayload());
            } catch (err) {
                planDirty = true;
                if (Date.now() - lastSaveError > 5000) {
                    lastSaveError = Date.now();
                    showToast(`Couldn't save your plan: ${err.message}`, 'error');
                }
            }
        });
        return planQueue;
    }

    // Closing the tab or signing out right after an edit still saves it.
    window.addEventListener('pagehide', () => {
        if (!planDirty) return;
        planDirty = false;
        RF.api('PUT', '/api/plan', planPayload(), { keepalive: true }).catch(() => {});
    });

    // ==================== TAB SWITCHING ====================

    function switchTab(tab) {
        currentTab = tab;
        ['dashboard', 'expenses', 'goals', 'scaler'].forEach((t) => {
            $(`tab-${t}`).hidden = t !== tab;
            const btn = $(`tab-btn-${t}`);
            btn.classList.toggle('is-active', t === tab);
            btn.setAttribute('aria-selected', String(t === tab));
        });

        if (tab === 'dashboard') renderDashboard();
        if (tab === 'expenses') renderExpenses();
        if (tab === 'goals') renderGoals();
        if (tab === 'scaler') renderScaler();
    }

    // ==================== TAB 1: DASHBOARD LOGIC ====================

    function updateIncome(field, val) {
        state.income[field] = toAmount(val);
        savePlanSoon();
        renderDashboard(false);
    }

    function updateBucket(id, val) {
        const b = state.buckets.find((x) => x.id === id);
        if (!b) return;
        b.amount = toAmount(val);
        savePlanSoon();
        renderDashboard(false);
    }

    function toggleEmiActive(checked) {
        state.emiActive = checked;
        planDirty = true;
        savePlanNow();
        renderDashboard(true);
        showToast(
            checked ? 'EMI marked active this month.' : `EMI OFF — ${formatINR(sumOf('Debt/Buffer'))} swept to Savings/Goals!`,
            checked ? 'info' : 'success'
        );
    }

    function renderDashboard(rebuildInputs = true) {
        const totalInflow = state.income.salary + state.income.support;
        const totalAllocated = state.buckets.reduce((s, b) => s + b.amount, 0);
        const diff = totalInflow - totalAllocated;

        const emiTotal = sumOf('Debt/Buffer');
        const dailyBudget = sumOf('Expenses');
        const totalExpensesSpent = monthSpent();
        const dailyRemaining = dailyBudget - totalExpensesSpent;

        // Calculate Invested & Saved
        const investmentsSum = sumOf('Investment', 'Safety');
        const goalsSum = sumOf('Goals');
        const emiSwept = state.emiActive ? 0 : emiTotal;
        const totalSaved = investmentsSum + goalsSum + emiSwept;
        const savingsPct = totalInflow > 0 ? Math.round((totalSaved / totalInflow) * 100) : 0;

        // Update KPI Cards
        $('kpi-inflow').textContent = formatINR(totalInflow);
        $('kpi-inflow-sub').textContent = `Salary ${formatINR(state.income.salary)} + Support ${formatINR(state.income.support)}`;

        $('kpi-saved').textContent = formatINR(totalSaved);
        $('kpi-savings-badge').textContent = `${savingsPct}%`;
        $('kpi-saved-sub').textContent = state.emiActive ? 'Investments + Safety + Goals' : 'Includes swept EMI buffer!';

        $('kpi-daily-rem').textContent = formatINR(dailyRemaining);
        $('kpi-daily-rem').className = `kpi-value ${dailyRemaining < 0 ? 'kpi-value--rose' : 'kpi-value--amber'}`;
        $('kpi-daily-sub').textContent = `Spent ${formatINR(totalExpensesSpent)} of ${formatINR(dailyBudget)}`;

        const safeEmiCap = Math.round(state.income.salary * 0.1);
        $('kpi-emi').textContent = formatINR(emiTotal);
        $('kpi-emi-sub').textContent = `10% salary guideline: ${formatINR(safeEmiCap)}`;
        const emiBadge = $('kpi-emi-badge');
        emiBadge.textContent = state.emiActive ? 'EMI Active' : 'Swept to Savings';
        emiBadge.className = `badge ${state.emiActive ? 'badge--rose' : 'badge--emerald'}`;

        renderBudgetBanner(diff, totalInflow, totalAllocated);

        // Sync Income Inputs & EMI Toggle
        if (rebuildInputs) {
            $('input-salary').value = state.income.salary;
            $('input-support').value = state.income.support;
            $('toggle-emi-active').checked = state.emiActive;
            renderBuckets(totalInflow);
        } else {
            // keep the sliders' range in step with income without rebuilding the box you're typing in
            const max = Math.max(25000, totalInflow);
            $('buckets-list').querySelectorAll('input[type="range"]').forEach((range) => {
                range.max = String(Math.max(max, Number(range.value)));
            });
        }

        renderDoughnut([investmentsSum, goalsSum, emiTotal, dailyBudget], totalAllocated);
        renderStrategyNote(emiTotal);
    }

    function renderBudgetBanner(diff, totalInflow, totalAllocated) {
        const banner = $('budget-status-banner');
        if (diff === 0) {
            banner.className = 'banner banner--balanced';
            banner.innerHTML = `
                <p class="banner-msg"><span aria-hidden="true">✅</span><span>Zero-Based Budget Balanced! Every rupee of ${formatINR(totalInflow)} is assigned.</span></p>
                <span class="banner-meta">Unallocated: ₹0</span>`;
        } else if (diff > 0) {
            banner.className = 'banner banner--unallocated';
            banner.innerHTML = `
                <p class="banner-msg"><span aria-hidden="true">ℹ️</span><span>You have <strong>${formatINR(diff)}</strong> unallocated. Consider adding it to SIPs, Stocks, or Goals.</span></p>
                <span class="banner-meta">Allocated: ${formatINR(totalAllocated)} / ${formatINR(totalInflow)}</span>`;
        } else {
            banner.className = 'banner banner--over';
            banner.innerHTML = `
                <p class="banner-msg"><span aria-hidden="true">⚠️</span><span>Over-Budget Warning! You have allocated <strong>${formatINR(Math.abs(diff))}</strong> more than your inflow.</span></p>
                <span class="banner-meta">Allocated: ${formatINR(totalAllocated)} / ${formatINR(totalInflow)}</span>`;
        }
    }

    function renderBuckets(totalInflow) {
        const max = Math.max(25000, totalInflow);
        $('buckets-list').innerHTML = state.buckets.map((b) => {
            const emiSweptBadge = b.category === 'Debt/Buffer' && !state.emiActive
                ? '<span class="badge badge--sm badge--swept">Swept to Savings/Goals</span>'
                : '';
            const name = escapeHtml(b.name);
            return `
                <div class="bucket-row" data-bucket="${escapeHtml(b.id)}">
                    <div class="bucket-info">
                        <span class="color-dot" style="background:${escapeHtml(b.color)}"></span>
                        <span class="bucket-name">${name}</span>
                        <span class="badge badge--sm ${CATEGORY_BADGES[b.category] || 'badge--slate'}">${escapeHtml(b.category)}</span>
                        ${emiSweptBadge}
                    </div>
                    <div class="bucket-controls">
                        <input type="range" min="0" max="${Math.max(max, b.amount)}" step="250" value="${b.amount}"
                            class="range bucket-range" aria-label="${name} slider">
                        <input type="number" min="0" step="100" value="${b.amount}" inputmode="numeric"
                            class="input input--compact" aria-label="${name} amount in rupees">
                    </div>
                </div>`;
        }).join('');
    }

    function renderDoughnut(chartData, totalAllocated) {
        const chartLabels = ['Investments & Safety', 'Goals (Travel/Short-Term)', state.emiActive ? 'Active EMI' : 'EMI Buffer (Swept)', 'Daily Spends'];
        const chartColors = [SLICE_COLORS.invest, SLICE_COLORS.goals, state.emiActive ? SLICE_COLORS.emiActive : SLICE_COLORS.emiSwept, SLICE_COLORS.daily];

        if (window.Chart) {
            if (doughnutChart) {
                doughnutChart.data.labels = chartLabels;
                doughnutChart.data.datasets[0].data = chartData;
                doughnutChart.data.datasets[0].backgroundColor = chartColors;
                doughnutChart.update('none');
            } else {
                Chart.defaults.font.family = "'Inter', system-ui, sans-serif";
                doughnutChart = new Chart($('budgetDoughnutChart'), {
                    type: 'doughnut',
                    data: {
                        labels: chartLabels,
                        datasets: [{
                            data: chartData,
                            backgroundColor: chartColors,
                            borderColor: CARD_SURFACE,
                            hoverBorderColor: CARD_SURFACE,
                            borderWidth: 3,
                            hoverOffset: 6,
                        }],
                    },
                    options: {
                        responsive: true,
                        maintainAspectRatio: false,
                        cutout: '68%',
                        animation: RF.reducedMotion ? false : undefined,
                        plugins: {
                            legend: { display: false },
                            tooltip: {
                                backgroundColor: '#0f172a',
                                borderColor: '#334155',
                                borderWidth: 1,
                                titleColor: '#f8fafc',
                                bodyColor: '#cbd5e1',
                                callbacks: {
                                    label: (ctx) => {
                                        const total = ctx.dataset.data.reduce((a, b) => a + b, 0);
                                        const pct = total > 0 ? ((ctx.parsed / total) * 100).toFixed(1) : 0;
                                        return ` ${formatINR(ctx.parsed)} (${pct}%)`;
                                    },
                                },
                            },
                        },
                    },
                });
            }
        }

        // Custom Legend
        $('doughnut-legend').innerHTML = chartLabels.map((lbl, i) => {
            const pct = totalAllocated > 0 ? ((chartData[i] / totalAllocated) * 100).toFixed(1) : 0;
            return `
                <div class="legend-item">
                    <span class="legend-swatch" style="background:${chartColors[i]}"></span>
                    <div>
                        <div class="legend-label">${lbl}</div>
                        <div class="legend-value">${formatINR(chartData[i])} <span class="legend-pct">(${pct}%)</span></div>
                    </div>
                </div>`;
        }).join('');
    }

    function renderStrategyNote(emiTotal) {
        const sipCore = amountOf('midcap') + amountOf('flexicap') + amountOf('emergency');
        $('strategy-note').innerHTML = `Your ${formatINR(sipCore)} SIP core + ${formatINR(amountOf('stocks'))} blue-chip stocks + ${formatINR(amountOf('gold'))} gold/silver builds a strong wealth engine early. Whenever you have <strong>no active EMI</strong>, keeping the toggle OFF automatically sweeps that ${formatINR(emiTotal)} into your savings rate—accelerating your Projector or Trip Fund by months!`;
    }

    // ==================== TAB 2: DAILY EXPENSE LOG ====================

    async function addExpense(e) {
        e.preventDefault();
        const date = $('exp-date').value;
        const desc = $('exp-desc').value.trim();
        const cat = $('exp-cat').value;
        const amount = Number($('exp-amount').value);

        if (!date || !desc || !amount || amount <= 0) return;

        const button = e.submitter || $('expense-form').querySelector('[type="submit"]');
        button.disabled = true;
        try {
            const { expense } = await RF.api('POST', '/api/expenses', { date, desc, cat, amount });
            state.expenses.push(expense);
            sortExpenses();
            $('exp-desc').value = '';
            $('exp-amount').value = '';
            renderExpenses();
            showToast(`Logged ${formatINR(expense.amount)} for ${expense.desc}`, 'success');
        } catch (err) {
            showToast(err.message, 'error');
        } finally {
            button.disabled = false;
        }
    }

    async function deleteExpense(id) {
        const expense = state.expenses.find((e) => e.id === id);
        if (!expense) return;
        const confirmed = await RF.confirm({
            title: 'Delete this expense?',
            text: `“${expense.desc}” (${formatINR(expense.amount)}) will be removed. This can't be undone.`,
            ok: 'Delete',
        });
        if (!confirmed) return;
        try {
            await RF.api('DELETE', `/api/expenses/${id}`);
            state.expenses = state.expenses.filter((e) => e.id !== id);
            renderExpenses();
            showToast('Expense removed.', 'info');
        } catch (err) {
            showToast(err.message, 'error');
        }
    }

    function renderExpenses() {
        const budget = sumOf('Expenses');
        const spent = monthSpent();
        const remaining = budget - spent;
        const pct = budget > 0 ? Math.min(100, Math.round((spent / budget) * 100)) : spent > 0 ? 100 : 0;

        // Days left in current month (today included)
        const now = new Date();
        const daysInMonth = new Date(now.getFullYear(), now.getMonth() + 1, 0).getDate();
        const daysLeft = Math.max(1, daysInMonth - now.getDate() + 1);
        const dailyAllowance = remaining > 0 ? Math.floor(remaining / daysLeft) : 0;

        $('exp-spent-total').textContent = formatINR(spent);
        $('exp-budget-total').textContent = formatINR(budget);
        $('exp-remaining-total').textContent = formatINR(remaining);
        $('exp-remaining-total').className = remaining < 0 ? 'text-rose' : 'text-emerald';
        $('exp-daily-allowance').textContent = `${formatINR(dailyAllowance)} / day (${daysLeft}d left)`;

        const bar = $('exp-progress-bar');
        bar.style.width = `${pct}%`;
        bar.className = `progress-bar ${pct >= 90 ? 'progress-bar--danger' : pct >= 70 ? 'progress-bar--warn' : 'progress-bar--ok'}`;

        // Filter Table
        const filterCat = $('exp-filter-cat').value;
        const search = $('exp-search').value.toLowerCase().trim();
        const filtered = state.expenses.filter((e) => {
            const matchCat = filterCat === 'ALL' || e.cat === filterCat;
            const matchSearch = !search || e.desc.toLowerCase().includes(search);
            return matchCat && matchSearch;
        });

        const tbody = $('expense-table-body');
        if (filtered.length === 0) {
            tbody.innerHTML = '<tr><td colspan="5" class="empty-row">No expenses found. Log your first daily spend above!</td></tr>';
            return;
        }

        tbody.innerHTML = filtered.map((e) => `
            <tr>
                <td class="muted nowrap">${escapeHtml(e.date)}</td>
                <td class="desc-cell">${escapeHtml(e.desc)}</td>
                <td><span class="pill">${escapeHtml(e.cat)}</span></td>
                <td class="num strong nowrap">${formatINR(e.amount)}</td>
                <td class="num">
                    <button type="button" class="link-btn link-btn--danger" data-delete-expense="${Number(e.id)}">Delete</button>
                </td>
            </tr>`).join('');
    }

    // ==================== TAB 3: GOALS & PORTFOLIO ====================

    function renderGoals() {
        const grid = $('goals-grid');
        if (state.goals.length === 0) {
            grid.innerHTML = '<div class="empty-state">No goals yet. Click "+ Add New Goal" to start tracking!</div>';
            return;
        }

        grid.innerHTML = state.goals.map((g) => {
            const pct = g.target > 0 ? Math.min(100, Math.round((g.saved / g.target) * 100)) : 0;
            const remaining = Math.max(0, g.target - g.saved);
            const monthsLeft = remaining === 0 ? 0 : g.monthly > 0 ? Math.ceil(remaining / g.monthly) : '∞';
            const id = Number(g.id);

            return `
                <div class="card goal-card">
                    <div class="stack">
                        <div class="goal-head">
                            <div class="goal-id">
                                <span class="goal-icon">${escapeHtml(g.icon || '🎯')}</span>
                                <div>
                                    <h3 class="goal-name">${escapeHtml(g.name)}</h3>
                                    <p class="card-desc">Monthly: <strong class="text-soft">${formatINR(g.monthly)}</strong></p>
                                </div>
                            </div>
                            <div class="goal-actions">
                                <button type="button" class="link-btn" data-edit-goal="${id}">Edit</button>
                                <button type="button" class="link-btn link-btn--danger" data-delete-goal="${id}" aria-label="Delete ${escapeHtml(g.name)}">✕</button>
                            </div>
                        </div>

                        <div class="goal-progress">
                            <div class="goal-meta goal-meta--top">
                                <span class="text-emerald">${formatINR(g.saved)} saved</span>
                                <span class="muted">Target: ${formatINR(g.target)}</span>
                            </div>
                            <div class="progress progress--sm">
                                <div class="progress-bar progress-bar--goal" style="width:${pct}%"></div>
                            </div>
                            <div class="goal-meta">
                                <span>${pct}% complete</span>
                                <span class="text-indigo strong">
                                    ${monthsLeft === 0 ? '🎉 Target Reached!' : `${monthsLeft} month${monthsLeft === 1 ? '' : 's'} to target`}
                                </span>
                            </div>
                        </div>
                    </div>

                    <button type="button" class="btn btn--contribute btn--block" data-contribute-goal="${id}">
                        + Log Monthly Contribution (${formatINR(g.monthly)})
                    </button>
                </div>`;
        }).join('');
    }

    async function contributeToGoal(id, button) {
        const g = state.goals.find((x) => x.id === id);
        if (!g) return;
        button.disabled = true; // one click, one contribution
        try {
            const res = await RF.api('POST', `/api/goals/${id}/contribute`);
            state.goals = state.goals.map((x) => (x.id === id ? res.goal : x));
            renderGoals();
            showToast(`Added ${formatINR(g.monthly)} to ${g.name}!`, 'success');
        } catch (err) {
            button.disabled = false;
            showToast(err.message, 'error');
        }
    }

    async function deleteGoal(id) {
        const g = state.goals.find((x) => x.id === id);
        if (!g) return;
        const confirmed = await RF.confirm({
            title: 'Delete this goal?',
            text: `“${g.name}” and its saved progress will be removed. This can't be undone.`,
            ok: 'Delete Goal',
        });
        if (!confirmed) return;
        try {
            await RF.api('DELETE', `/api/goals/${id}`);
            state.goals = state.goals.filter((x) => x.id !== id);
            renderGoals();
            showToast('Goal deleted.', 'info');
        } catch (err) {
            showToast(err.message, 'error');
        }
    }

    function openAddGoalModal() {
        RF.openModal(`
            <h3 class="modal-title">Add New Financial Goal</h3>
            <form id="goal-form" class="modal-form">
                <label class="field">
                    <span class="label">Goal Name</span>
                    <input name="name" type="text" required maxlength="80" placeholder="e.g., MacBook Air, Ladakh Bike Trip" class="input">
                </label>
                <div class="grid-2--always">
                    <label class="field">
                        <span class="label">Target Amount (₹)</span>
                        <input name="target" type="number" min="500" required value="50000" class="input">
                    </label>
                    <label class="field">
                        <span class="label">Already Saved (₹)</span>
                        <input name="saved" type="number" min="0" required value="0" class="input">
                    </label>
                </div>
                <div class="grid-2--always">
                    <label class="field">
                        <span class="label">Monthly Contribution (₹)</span>
                        <input name="monthly" type="number" min="100" required value="2000" class="input">
                    </label>
                    <label class="field">
                        <span class="label">Emoji Icon</span>
                        <input name="icon" type="text" value="🎯" maxlength="8" class="input">
                    </label>
                </div>
                <div class="modal-actions">
                    <button type="button" class="btn btn--secondary btn--sm" data-close-modal>Cancel</button>
                    <button type="submit" class="btn btn--indigo btn--sm">Create Goal</button>
                </div>
            </form>`);
        $('goal-form').addEventListener('submit', (e) => saveGoal(e, null));
    }

    function openEditGoalModal(id) {
        const g = state.goals.find((x) => x.id === id);
        if (!g) return;
        RF.openModal(`
            <h3 class="modal-title">Edit Goal: ${escapeHtml(g.name)}</h3>
            <form id="goal-form" class="modal-form">
                <label class="field">
                    <span class="label">Goal Name</span>
                    <input name="name" type="text" required maxlength="80" value="${escapeHtml(g.name)}" class="input">
                </label>
                <div class="grid-3--always">
                    <label class="field">
                        <span class="label">Target (₹)</span>
                        <input name="target" type="number" min="100" required value="${Number(g.target)}" class="input">
                    </label>
                    <label class="field">
                        <span class="label">Saved (₹)</span>
                        <input name="saved" type="number" min="0" required value="${Number(g.saved)}" class="input">
                    </label>
                    <label class="field">
                        <span class="label">Monthly (₹)</span>
                        <input name="monthly" type="number" min="0" required value="${Number(g.monthly)}" class="input">
                    </label>
                </div>
                <div class="modal-actions">
                    <button type="button" class="btn btn--secondary btn--sm" data-close-modal>Cancel</button>
                    <button type="submit" class="btn btn--primary btn--sm">Save Changes</button>
                </div>
            </form>`);
        $('goal-form').addEventListener('submit', (e) => saveGoal(e, g.id));
    }

    async function saveGoal(e, id) {
        e.preventDefault();
        const form = e.target;
        const data = Object.fromEntries(new FormData(form));
        const button = form.querySelector('[type="submit"]');
        button.disabled = true;
        try {
            if (id) {
                const { goal } = await RF.api('PUT', `/api/goals/${id}`, data);
                state.goals = state.goals.map((g) => (g.id === id ? goal : g));
            } else {
                const { goal } = await RF.api('POST', '/api/goals', data);
                state.goals.push(goal);
            }
            RF.closeModal();
            renderGoals();
            showToast(id ? 'Goal updated!' : 'New goal created!', 'success');
        } catch (err) {
            button.disabled = false;
            showToast(err.message, 'error');
        }
    }

    // ==================== TAB 4: PROMOTION & SALARY SCALER ====================

    let previewRequest = null;

    const clampSalary = (val) => Math.min(100000000, toAmount(val));

    // Typing in the box never snaps it to the slider's range; the slider just follows.
    function syncScalerSalary(val, fromSlider) {
        const num = clampSalary(val);
        if (fromSlider) {
            $('scaler-salary-input').value = num;
        } else {
            $('scaler-salary-slider').value = String(Math.min(SCALER.max, Math.max(SCALER.min, num)));
        }
        $('scaler-salary-display').textContent = formatINR(num);
        requestScalerPreview();
    }

    // The 50/25/25 maths runs on the server (finance.scale_plan), so the page and the
    // "Apply" button always agree.
    async function fetchScalerPreview() {
        const salary = clampSalary($('scaler-salary-input').value);
        const includeSupport = $('scaler-include-support').checked ? 1 : 0;
        if (previewRequest) previewRequest.abort();
        previewRequest = new AbortController();
        try {
            const preview = await RF.api('GET', `/api/scaler?salary=${salary}&include_support=${includeSupport}`, undefined, {
                signal: previewRequest.signal,
            });
            renderScalerPreview(preview);
        } catch (err) {
            if (err.name !== 'AbortError') showToast(err.message, 'error');
        }
    }
    const requestScalerPreview = RF.debounce(fetchScalerPreview, 120);

    function renderScaler() {
        $('scaler-base-total').textContent = formatINR(state.buckets.reduce((s, b) => s + b.amount, 0));
        $('scaler-support-label').textContent = `Include ${formatINR(state.income.support)} Parental Support?`;
        $('scaler-salary-display').textContent = formatINR(clampSalary($('scaler-salary-input').value));
        // the preview starts from your saved plan, so save any edit still waiting first
        savePlanNow().then(fetchScalerPreview);
    }

    function renderScalerPreview(p) {
        $('scaler-total-inflow-badge').textContent = `New Total: ${formatINR(p.newTotal)}`;

        // Render Comparison Table
        $('scaler-comparison-body').innerHTML = p.rows.map((row) => {
            const diffClass = row.diff > 0 ? 'diff--up' : row.diff < 0 ? 'diff--down' : 'diff--flat';
            const diffText = row.diff > 0 ? `+${formatINR(row.diff)}` : row.diff < 0 ? formatINR(row.diff) : '—';
            return `
                <tr>
                    <td class="name-cell">${escapeHtml(row.name)}</td>
                    <td class="num muted">${formatINR(row.current)}</td>
                    <td class="num strong">${formatINR(row.scaled)}</td>
                    <td class="num diff ${diffClass}">${diffText}</td>
                </tr>`;
        }).join('');

        renderProjection(p.projection);
    }

    // Only the top segment of each stack gets rounded corners; the base stays square.
    function isTopSegment(ctx) {
        const datasets = ctx.chart.data.datasets;
        for (let i = ctx.datasetIndex + 1; i < datasets.length; i += 1) {
            if (ctx.chart.isDatasetVisible(i) && (datasets[i].data[ctx.dataIndex] || 0) > 0) return false;
        }
        return true;
    }

    function renderProjection(projection) {
        if (window.Chart) {
            if (projectionChart) {
                projection.series.forEach((series, i) => { projectionChart.data.datasets[i].data = series.values; });
                projectionChart.update('none');
            } else {
                projectionChart = new Chart($('wealthProjectionChart'), {
                    type: 'bar',
                    data: {
                        labels: projection.labels,
                        datasets: projection.series.map((series) => ({
                            label: series.label,
                            data: series.values,
                            backgroundColor: series.color,
                            borderColor: CARD_SURFACE,
                            // a 2px gap in the card colour between stacked segments
                            borderWidth: (ctx) => (ctx.datasetIndex === 0 ? 0 : { top: 0, right: 0, bottom: 2, left: 0 }),
                            borderSkipped: false,
                            borderRadius: (ctx) => (isTopSegment(ctx) ? { topLeft: 6, topRight: 6, bottomLeft: 0, bottomRight: 0 } : 0),
                        })),
                    },
                    options: {
                        responsive: true,
                        maintainAspectRatio: false,
                        animation: RF.reducedMotion ? false : undefined,
                        interaction: { mode: 'index', intersect: false },
                        scales: {
                            x: { stacked: true, grid: { display: false }, ticks: { color: '#94a3b8' } },
                            y: {
                                stacked: true,
                                grid: { color: '#1e293b' },
                                ticks: {
                                    color: '#94a3b8',
                                    callback: (v) => '₹' + (v >= 100000 ? (v / 100000).toFixed(1) + 'L' : (v / 1000).toFixed(0) + 'k'),
                                },
                            },
                        },
                        plugins: {
                            legend: { labels: { color: '#cbd5e1', boxWidth: 12, font: { size: 11 } } },
                            tooltip: {
                                backgroundColor: '#0f172a',
                                borderColor: '#334155',
                                borderWidth: 1,
                                callbacks: {
                                    label: (ctx) => ` ${ctx.dataset.label}: ${formatINR(ctx.parsed.y)}`,
                                },
                            },
                        },
                    },
                });
            }
        }

        $('projection-summary').innerHTML = projection.years.map((y, i) => `
            <div class="summary-item">
                <div class="summary-label">${y} Year${y > 1 ? 's' : ''} Corpus</div>
                <div class="summary-value">${formatINR(projection.totals[i])}</div>
            </div>`).join('');
    }

    async function applyScaledPlan(button) {
        const salary = clampSalary($('scaler-salary-input').value);
        const includeSupport = $('scaler-include-support').checked;
        button.disabled = true;
        try {
            await savePlanNow();
            const res = await RF.api('POST', '/api/scaler/apply', { salary, includeSupport });
            state = res.state;
            switchTab('dashboard');
            showToast(`Applied scaled plan for ${formatINR(salary)} salary!`, 'success');
        } catch (err) {
            showToast(err.message, 'error');
        } finally {
            button.disabled = false;
        }
    }

    // ==================== DATA EXPORT / IMPORT / RESET ====================

    async function exportData() {
        await savePlanNow(); // the backup includes any edit made a moment ago
        window.location.href = '/api/export';
        showToast('Backup exported as JSON!', 'success');
    }

    async function importData(event) {
        const input = event.target;
        const file = input.files[0];
        input.value = '';
        if (!file) return;
        const confirmed = await RF.confirm({
            title: 'Import this backup?',
            text: `“${file.name}” will replace your budget plan, expenses and goals. Export a backup first if you might want them back.`,
            ok: 'Import & Replace',
            tone: 'indigo',
        });
        if (!confirmed) return;
        try {
            const text = await file.text();
            await savePlanNow();
            const res = await RF.api('POST', '/api/import', text);
            state = res.state;
            switchTab(currentTab);
            showToast(res.message || 'Data imported successfully!', 'success');
        } catch (err) {
            showToast(err.message || 'Invalid JSON backup file.', 'error');
        }
    }

    async function confirmReset() {
        const confirmed = await RF.confirm({
            title: 'Reset RupeeFlow to Defaults?',
            text: 'This will restore the starter budget plan for your income and switch EMI off. Your logged expenses and goals are kept.',
            ok: 'Yes, Reset Plan',
        });
        if (!confirmed) return;
        try {
            await savePlanNow();
            const res = await RF.api('POST', '/api/reset');
            state = res.state;
            switchTab('dashboard');
            showToast('Budget plan reset to your starter plan.', 'info');
        } catch (err) {
            showToast(err.message, 'error');
        }
    }

    // ==================== EVENTS ====================

    document.querySelectorAll('[data-tab]').forEach((btn) => {
        btn.addEventListener('click', () => switchTab(btn.dataset.tab));
    });

    $('input-salary').addEventListener('input', (e) => updateIncome('salary', e.target.value));
    $('input-support').addEventListener('input', (e) => updateIncome('support', e.target.value));
    $('toggle-emi-active').addEventListener('change', (e) => toggleEmiActive(e.target.checked));
    $('buckets-list').addEventListener('input', (e) => {
        const row = e.target.closest('[data-bucket]');
        if (!row) return;
        const [range, number] = row.querySelectorAll('input');
        if (e.target === range) number.value = range.value;
        else range.value = number.value;
        updateBucket(row.dataset.bucket, e.target.value);
    });

    $('expense-form').addEventListener('submit', addExpense);
    $('exp-filter-cat').addEventListener('change', renderExpenses);
    $('exp-search').addEventListener('input', renderExpenses);
    $('expense-table-body').addEventListener('click', (e) => {
        const btn = e.target.closest('[data-delete-expense]');
        if (btn) deleteExpense(Number(btn.dataset.deleteExpense));
    });

    $('btn-add-goal').addEventListener('click', openAddGoalModal);
    $('goals-grid').addEventListener('click', (e) => {
        const edit = e.target.closest('[data-edit-goal]');
        if (edit) return openEditGoalModal(Number(edit.dataset.editGoal));
        const remove = e.target.closest('[data-delete-goal]');
        if (remove) return deleteGoal(Number(remove.dataset.deleteGoal));
        const contribute = e.target.closest('[data-contribute-goal]');
        if (contribute) return contributeToGoal(Number(contribute.dataset.contributeGoal), contribute);
        return undefined;
    });

    $('scaler-salary-slider').addEventListener('input', (e) => syncScalerSalary(e.target.value, true));
    $('scaler-salary-input').addEventListener('input', (e) => syncScalerSalary(e.target.value, false));
    $('scaler-include-support').addEventListener('change', requestScalerPreview);
    $('btn-apply-scaler').addEventListener('click', (e) => applyScaledPlan(e.currentTarget));

    $('btn-export').addEventListener('click', exportData);
    $('import-file').addEventListener('change', importData);
    $('btn-reset').addEventListener('click', confirmReset);

    // Initialize App on Load
    $('exp-date').value = todayISO();
    switchTab('dashboard');
})();
