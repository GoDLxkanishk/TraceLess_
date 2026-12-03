document.addEventListener("DOMContentLoaded", () => {
  document.querySelectorAll(".flash").forEach((el) => {
    window.setTimeout(() => { el.classList.add("fade-away"); }, 4200);
  });
});