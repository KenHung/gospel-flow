(function () {
    var NODE_MAP = {
        P0:      { phase: 0, qs: [1], rebut: false },
        ROUTE:   { phase: 0, qs: [1], rebut: false },
        EXIT:    { phase: 0, qs: [],  rebut: true  },
        SKIP:    { phase: 3, qs: [17, 21], rebut: true },
        P1a:     { phase: 1, qs: [2, 3, 4, 5, 6], rebut: false },
        P1b:     { phase: 1, qs: [7], rebut: true  },
        P1c:     { phase: 1, qs: [8], rebut: true  },
        P1d:     { phase: 1, qs: [9], rebut: true  },
        T1:      { phase: 1, qs: [6, 8, 9], rebut: false },
        DETOUR1: { phase: 1, qs: [],  rebut: true  },
        P2a:     { phase: 2, qs: [10, 11, 14], rebut: false },
        P2b:     { phase: 2, qs: [13, 15], rebut: true },
        T2a:     { phase: 2, qs: [12, 13, 15], rebut: false },
        P2c:     { phase: 2, qs: [16], rebut: false },
        T2b:     { phase: 2, qs: [11, 16], rebut: false },
        RETRY:   { phase: 2, qs: [10, 11, 13, 14], rebut: true },
        VERIFY:  { phase: 3, qs: [17, 18, 19, 20, 21, 22, 23], rebut: false },
        GATE3:   { phase: 3, qs: [17, 19, 23], rebut: true },
        T3:      { phase: 4, qs: [24, 30, 31], rebut: false },
        HABITS:  { phase: 4, qs: [25, 26, 27, 28, 29], rebut: false },
        MISSION: { phase: 4, qs: [32, 33], rebut: false },
        Q34:     { phase: 4, qs: [34], rebut: false }
    };

    var pills = document.querySelectorAll('#diagramStagePills .diagram-pill');
    var groups = document.querySelectorAll('.diagram-svg .stage-group');
    var nodes = document.querySelectorAll('.diagram-svg .block-node');
    var panels = document.querySelectorAll('.phase-section[data-phase-panel]');
    var firstNodeByPhase = ['P0', 'P1a', 'P2a', 'VERIFY', 'T3'];

    function clearSpotlights() {
        document.querySelectorAll('.question-row.is-spotlight').forEach(function (el) {
            el.classList.remove('is-spotlight');
        });
        document.querySelectorAll('.rebuttal-card.is-spotlight').forEach(function (el) {
            el.classList.remove('is-spotlight');
        });
    }

    function showPhase(stage) {
        pills.forEach(function (p) {
            p.classList.toggle('is-active', p.dataset.stage === String(stage));
        });
        groups.forEach(function (g) {
            g.classList.toggle('is-dimmed', stage !== 'all' && g.dataset.stageGroup !== String(stage));
        });
        panels.forEach(function (sec) {
            sec.classList.toggle('is-hidden-panel', stage !== 'all' && sec.dataset.phasePanel !== String(stage));
        });
    }

    function selectNode(nodeId, scrollIntoView) {
        var cfg = NODE_MAP[nodeId];
        if (!cfg) return;

        nodes.forEach(function (n) {
            n.classList.toggle('is-selected', n.dataset.node === nodeId);
        });

        showPhase(cfg.phase);
        clearSpotlights();

        var sec = document.getElementById('phase-' + cfg.phase);
        if (!sec) return;

        if (cfg.qs.length > 0) {
            sec.querySelectorAll('.question-row').forEach(function (row) {
                var badge = row.querySelector('.q-badge');
                if (!badge) return;
                var qNum = Number(badge.textContent.trim());
                if (cfg.qs.indexOf(qNum) !== -1) {
                    row.classList.add('is-spotlight');
                }
            });
        }
        if (cfg.rebut) {
            var card = sec.querySelector('.rebuttal-card');
            if (card) card.classList.add('is-spotlight');
        }

        if (scrollIntoView) {
            sec.scrollIntoView({ behavior: 'smooth', block: 'start' });
        }
    }

    pills.forEach(function (pill) {
        pill.addEventListener('click', function () {
            var st = pill.dataset.stage;
            clearSpotlights();
            if (st === 'all') {
                nodes.forEach(function (n) { n.classList.remove('is-selected'); });
                showPhase('all');
            } else {
                selectNode(firstNodeByPhase[Number(st)], false);
            }
        });
    });

    nodes.forEach(function (node) {
        node.addEventListener('click', function () {
            selectNode(node.dataset.node, true);
        });
    });

    // Boot cleanly on Phase 0 (single-source-of-truth view)
    selectNode('P0', false);
})();
