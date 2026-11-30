const gallery = document.querySelector("[data-gallery]");
const slides = Array.from(gallery.querySelectorAll(".gallery-slide"));
const lightbox = document.querySelector("[data-gallery-dialog]");
const lightboxImage = lightbox.querySelector("[data-lightbox-image]");
const lightboxCaption = lightbox.querySelector("[data-lightbox-caption]");
const lightboxStatus = lightbox.querySelector("[data-lightbox-status]");
let currentIndex = 0;

function showLightboxImage(index) {
  currentIndex = (index + slides.length) % slides.length;
  const image = slides[currentIndex].querySelector("img");
  lightboxImage.src = image.currentSrc || image.src;
  lightboxImage.alt = image.alt;
  lightboxCaption.textContent = slides[currentIndex].querySelector("figcaption").textContent;
  lightboxStatus.textContent = `${currentIndex + 1} von ${slides.length}`;
}

slides.forEach((slide, index) => {
  slide.querySelector("[data-gallery-open]").addEventListener("click", () => {
    showLightboxImage(index);
    lightbox.showModal();
  });
});

lightbox.querySelector("[data-gallery-close]").addEventListener("click", () => {
  lightbox.close();
});
lightbox.querySelector("[data-lightbox-prev]").addEventListener("click", () => {
  showLightboxImage(currentIndex - 1);
});
lightbox.querySelector("[data-lightbox-next]").addEventListener("click", () => {
  showLightboxImage(currentIndex + 1);
});
lightbox.addEventListener("click", (event) => {
  if (event.target === lightbox) {
    lightbox.close();
  }
});
lightbox.addEventListener("keydown", (event) => {
  if (event.key === "ArrowLeft") {
    showLightboxImage(currentIndex - 1);
  } else if (event.key === "ArrowRight") {
    showLightboxImage(currentIndex + 1);
  }
});
lightbox.addEventListener("close", () => {
  slides[currentIndex].querySelector("[data-gallery-open]").focus();
});
