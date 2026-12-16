document.addEventListener("DOMContentLoaded", function () {
  var dialog = document.getElementById("new-booking-dialog");
  if (!dialog) return;

  var activitySelect = dialog.querySelector("#booking-activity");
  var dateInput = dialog.querySelector("#booking-date");
  var slotSelect = dialog.querySelector("#booking-slot");
  var placeholder = slotSelect.options[0];
  var slotOptions = Array.prototype.slice.call(slotSelect.options, 1);

  function updateAvailableTimes() {
    var activityId = activitySelect.value;
    var selectedDate = dateInput.value;
    var count = 0;

    slotOptions.forEach(function (option) {
      var available =
        option.dataset.activityId === activityId &&
        option.dataset.date === selectedDate;
      option.hidden = !available;
      option.disabled = !available;
      if (available) count++;
    });

    if (slotSelect.value) {
      var selectedOption = slotSelect.options[slotSelect.selectedIndex];
      if (selectedOption.disabled) slotSelect.value = "";
    }

    slotSelect.disabled = count === 0;
    placeholder.textContent = count
      ? "Select an available time"
      : "No available times for this activity and date";
  }

  document.querySelectorAll("[data-open-booking]").forEach(function (button) {
    button.addEventListener("click", function () {
      dialog.showModal();
      updateAvailableTimes();
    });
  });

  dialog.querySelectorAll("[data-close-booking]").forEach(function (button) {
    button.addEventListener("click", function () {
      dialog.close();
    });
  });

  activitySelect.addEventListener("change", updateAvailableTimes);
  dateInput.addEventListener("change", updateAvailableTimes);
  updateAvailableTimes();

  if (dialog.dataset.openOnLoad === "true") dialog.showModal();
});
