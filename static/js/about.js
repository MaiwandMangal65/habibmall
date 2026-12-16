(function () {
	var revealItems = document.querySelectorAll('[data-about-reveal]');
	var prefersReducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;

	if (prefersReducedMotion || !('IntersectionObserver' in window)) {
		revealItems.forEach(function (item) {
			item.classList.add('is-visible');
		});
		return;
	}

	var observer = new IntersectionObserver(function (entries, activeObserver) {
		entries.forEach(function (entry) {
			if (entry.isIntersecting) {
				entry.target.classList.add('is-visible');
				activeObserver.unobserve(entry.target);
			}
		});
	}, { threshold: 0.12, rootMargin: '0px 0px -24px 0px' });

	revealItems.forEach(function (item, index) {
		item.style.setProperty('--about-reveal-delay', Math.min(index, 5) * 65 + 'ms');
		item.classList.add('about-reveal');
		var itemBounds = item.getBoundingClientRect();
		if (itemBounds.top < window.innerHeight && itemBounds.bottom > 0) {
			item.classList.add('is-visible');
		} else {
			observer.observe(item);
		}
	});
}());
