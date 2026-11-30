const gallery = document.querySelector("[data-gallery]");
const slides = Array.from(gallery.querySelectorAll(".gallery-slide"));
const controls = gallery.querySelector("[data-gallery-controls]");
const dots = Array.from(gallery.querySelectorAll("[data-gallery-dot]"));
const status = gallery.querySelector("[data-gallery-status]");
const lightbox = document.querySelector("[data-gallery-dialog]");
const lightboxImage = lightbox.querySelector("[data-lightbox-image]");
const lightboxCaption = lightbox.querySelector("[data-lightbox-caption]");
const lightboxStatus = lightbox.querySelector("[data-lightbox-status]");
let currentIndex = 0;

function updateLightbox() {
  const image = slides[currentIndex].querySelector("img");
  lightboxImage.src = image.currentSrc || image.src;
  lightboxImage.alt = image.alt;
  lightboxCaption.textContent = slides[currentIndex].querySelector("figcaption").textContent;
  lightboxStatus.textContent = `${currentIndex + 1} von ${slides.length}`;
}

function showSlide(index) {
  currentIndex = (index + slides.length) % slides.length;
  slides.forEach((slide, slideIndex) => {
    slide.hidden = slideIndex !== currentIndex;
  });
  dots.forEach((dot, dotIndex) => {
    if (dotIndex === currentIndex) {
      dot.setAttribute("aria-current", "true");
    } else {
      dot.removeAttribute("aria-current");
    }
  });
  status.textContent = `${currentIndex + 1} von ${slides.length}`;

  if (lightbox.open) {
    updateLightbox();
  }
}

gallery.querySelector("[data-gallery-prev]").addEventListener("click", () => {
  showSlide(currentIndex - 1);
});
gallery.querySelector("[data-gallery-next]").addEventListener("click", () => {
  showSlide(currentIndex + 1);
});
dots.forEach((dot, index) => {
  dot.addEventListener("click", () => showSlide(index));
});
slides.forEach((slide, index) => {
  slide.querySelector("[data-gallery-open]").addEventListener("click", () => {
    showSlide(index);
    updateLightbox();
    lightbox.showModal();
  });
});

lightbox.querySelector("[data-gallery-close]").addEventListener("click", () => {
  lightbox.close();
});
lightbox.querySelector("[data-lightbox-prev]").addEventListener("click", () => {
  showSlide(currentIndex - 1);
});
lightbox.querySelector("[data-lightbox-next]").addEventListener("click", () => {
  showSlide(currentIndex + 1);
});
lightbox.addEventListener("click", (event) => {
  if (event.target === lightbox) {
    lightbox.close();
  }
});
lightbox.addEventListener("keydown", (event) => {
  if (event.key === "ArrowLeft") {
    showSlide(currentIndex - 1);
  } else if (event.key === "ArrowRight") {
    showSlide(currentIndex + 1);
  }
});
lightbox.addEventListener("close", () => {
  slides[currentIndex].querySelector("[data-gallery-open]").focus();
});

showSlide(0);
controls.hidden = false;
