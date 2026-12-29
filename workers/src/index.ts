/**
 * Placeholder entry for the workers workspace.
 *
 * Temporal workflows run self-hosted. The real worker is the Python Temporal
 * worker in services/api/app/temporal_worker.py (control and heavy queues);
 * this TypeScript workspace stays an unused skeleton until a Node-side worker
 * has its own batch.
 */
export const worker = 'workers: skeleton, Temporal worker lives in services/api/app/temporal_worker.py' as const
