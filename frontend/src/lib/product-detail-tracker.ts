export interface TrackedProductDetail<T> {
  productId: string;
  detail: T | null;
}

/**
 * Keeps only the most recently selected product detail request.
 *
 * Async responses for an older product are ignored, and dispose() suppresses
 * both state updates and error messages after the component unmounts.
 */
export class ProductDetailRequestTracker<T> {
  private latestProductId: string | null = null;
  private disposed = false;

  activate(): void {
    this.disposed = false;
  }

  select(productId: string): void {
    this.latestProductId = productId;
  }

  isCurrent(productId: string): boolean {
    return !this.disposed && this.latestProductId === productId;
  }

  resolve(productId: string, detail: T): TrackedProductDetail<T> | null {
    if (!this.isCurrent(productId)) return null;
    return { productId, detail };
  }

  fail(productId: string): boolean {
    return this.isCurrent(productId);
  }

  reset(): void {
    this.latestProductId = null;
  }

  dispose(): void {
    this.disposed = true;
    this.latestProductId = null;
  }
}
