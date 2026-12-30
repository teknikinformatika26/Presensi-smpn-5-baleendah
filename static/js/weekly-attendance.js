(function () {
    const panels = document.querySelectorAll("[data-weekly-attendance]");

    panels.forEach((panel) => {
        const buttons = Array.from(panel.querySelectorAll(".attendance-tube"));
        const detail = panel.querySelector(".weekly-detail");
        const period = panel.querySelector("[data-week-period]");
        let selectedIndex = Math.min(
            Math.max(Number(panel.dataset.selectedIndex) || 0, 0),
            buttons.length - 1
        );
        let refreshing = false;

        function updateTube(button, day) {
            button.classList.remove(
                "is-data",
                "is-holiday",
                "is-pending",
                "is-perfect",
                "has-absence"
            );
            button.classList.add(`is-${day.state}`);
            if (day.has_data) {
                button.classList.add(day.is_perfect ? "is-perfect" : "has-absence");
            }

            button.dataset.date = day.date;
            button.dataset.label = day.label;
            button.dataset.dateLabel = day.date_label;
            button.dataset.state = day.state;
            button.dataset.holidayName = day.holiday_name || "";
            button.dataset.hadir = day.hadir;
            button.dataset.sakit = day.sakit;
            button.dataset.izin = day.izin;
            button.dataset.alpa = day.alpa;
            button.dataset.percentage =
                day.percentage === null ? "" : day.percentage;
            button.querySelector(".tube-percentage").textContent =
                day.percentage_label;
            button.querySelector(".tube-day").textContent = day.label;
            button.querySelector(".tube-date").textContent = day.date_label;

            const shell = button.querySelector(".tube-shell");
            if (day.state === "data") {
                let water = shell.querySelector("[data-water]");
                if (!water) {
                    water = document.createElement("span");
                    water.className = "tube-water";
                    water.dataset.water = "";
                    water.style.setProperty("--water-level", "0%");
                    ["tube-wave-front", "tube-wave-back"].forEach((className) => {
                        const wave = document.createElement("span");
                        wave.className = `tube-wave ${className}`;
                        water.appendChild(wave);
                    });
                    shell.replaceChildren(water);
                    window.requestAnimationFrame(() => {
                        water.style.setProperty(
                            "--water-level",
                            `${day.percentage}%`
                        );
                    });
                } else {
                    water.style.setProperty(
                        "--water-level",
                        `${day.percentage}%`
                    );
                }
            } else {
                shell.replaceChildren();
                const stateLabel = document.createElement("span");
                stateLabel.className =
                    day.state === "holiday"
                        ? "tube-holiday-label"
                        : "tube-empty-mark";
                stateLabel.textContent =
                    day.state === "holiday" ? "Libur" : "–";
                shell.appendChild(stateLabel);
            }

            button.setAttribute(
                "aria-label",
                `${day.label}, ${day.date_label}, ${day.percentage_label}`
            );
        }

        function updateDetail(button) {
            if (button.dataset.state === "holiday") {
                detail.textContent = `${button.dataset.label} · Libur${
                    button.dataset.holidayName
                        ? `: ${button.dataset.holidayName}`
                        : ""
                }`;
            } else if (button.dataset.state === "data") {
                detail.textContent =
                    `${button.dataset.label} · Hadir ${button.dataset.hadir}` +
                    ` · Sakit ${button.dataset.sakit}` +
                    ` · Izin ${button.dataset.izin}` +
                    ` · Alpa ${button.dataset.alpa}`;
            } else {
                detail.textContent = `${button.dataset.label} · belum terisi`;
            }
        }

        function selectDay(index) {
            selectedIndex = index;
            buttons.forEach((button, buttonIndex) => {
                button.setAttribute(
                    "aria-pressed",
                    buttonIndex === selectedIndex ? "true" : "false"
                );
            });
            updateDetail(buttons[selectedIndex]);
        }

        buttons.forEach((button, index) => {
            button.addEventListener("mouseenter", () => selectDay(index));
            button.addEventListener("focus", () => selectDay(index));
            button.addEventListener("click", () => selectDay(index));
        });

        async function refresh() {
            if (refreshing || document.visibilityState !== "visible") {
                return;
            }
            refreshing = true;
            try {
                const response = await fetch(panel.dataset.endpoint, {
                    credentials: "same-origin",
                    cache: "no-store",
                    headers: { Accept: "application/json" }
                });
                if (!response.ok) {
                    throw new Error(`Weekly attendance request failed: ${response.status}`);
                }
                const data = await response.json();
                if (!Array.isArray(data.days) || data.days.length !== buttons.length) {
                    throw new Error("Weekly attendance response has an invalid shape.");
                }
                data.days.forEach((day, index) => updateTube(buttons[index], day));
                period.textContent = data.period_label;
                updateDetail(buttons[selectedIndex]);
            } catch (error) {
                console.warn("Grafik kehadiran mingguan tidak dapat diperbarui.", error);
            } finally {
                refreshing = false;
            }
        }

        const initialButton = buttons[selectedIndex];
        if (initialButton) {
            selectDay(selectedIndex);
        }
        window.setInterval(refresh, 30000);
        document.addEventListener("visibilitychange", () => {
            if (document.visibilityState === "visible") {
                refresh();
            }
        });
    });
})();
