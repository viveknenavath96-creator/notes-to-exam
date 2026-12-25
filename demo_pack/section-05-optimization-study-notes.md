# Section 5 · Optimization & Regularization Study Notes

CS 230 · Machine Learning Foundations · Revision notes for Lectures 03–04

## Optimization pitfalls: convexity, saddle points, and batch size

Convexity is a strong guarantee: for a convex loss, every local minimum is a global minimum, and gradient descent with a suitable step size converges to it. Mean squared error with linear regression and cross-entropy with logistic regression are both convex. Neural networks are not: their loss surfaces are non-convex and contain many local minima, flat plateaus, and saddle points.

**Saddle point** is a stationary point where the curvature is positive in some directions and negative in others. The gradient is zero there, yet the point is a minimum along some directions and a maximum along others.

In high-dimensional networks, saddle points are far more common than poor local minima. Most zero-gradient points have only a few negative-curvature directions, so stochastic noise and momentum help escape them. A plateau is a region where gradients are tiny; adaptive optimizers and a sensible learning-rate schedule move through it faster.

- **Batch gradient descent** uses the full dataset for each update: low gradient noise, expensive steps, and fewer updates per epoch.
- **Stochastic gradient descent** uses one example per update: high noise can escape saddle points and sharp minima, but the loss fluctuates.
- **Mini-batch gradient descent** balances the two. Larger batches give smoother gradients and better hardware utilisation, but often need a larger learning rate and more epochs to match the generalisation of small batches.

A useful rule of thumb: when the batch size is multiplied by k, scale the learning rate by roughly k for SGD-style updates, or use the linear scaling rule together with a short warm-up period. Adam already adapts per-parameter step sizes, but it still benefits from warm-up on transformers and other deep architectures.

<!-- page break -->

## Regularization in deep networks and exam traps

Deep networks have millions of parameters and can memorise random labels, so regularization is not optional. Weight decay is L2 regularization applied to network weights: it adds λ/2 times the squared norm of the weights to the loss, shrinking weights toward zero. In Adam, decoupled weight decay (AdamW) applies the penalty directly to the weights rather than through the adaptive gradient, which generalises better.

**Dropout** randomly deactivates each neuron with probability p on every training step. During training the surviving activations are scaled by 1/(1−p); at test time all neurons are kept, so the expected output stays consistent.

Data augmentation is another regulariser: random crops, flips, colour jitter and mixup enlarge the effective training set without new labels. Early stopping uses the validation loss as a proxy for generalisation and restores the best checkpoint, which implicitly limits how far the weights travel from their initialisation.

- **Exam trap — “L1 always beats L2.”** L1 gives sparsity and feature selection, but L2 handles correlated features more gracefully and is the usual choice in deep networks.
- **Exam trap — tuning on the test set.** Always select hyperparameters on validation folds and report the test score once, at the very end.
- **Exam trap — confusing dropout's train and test behaviour.** Dropout is active only during training; at inference the full network is used.
- **Exam trap — assuming lower training loss means a better model.** Compare validation or cross-validated loss instead.

Finally, remember that regularisation strength interacts with model size, dataset size, and training duration. A large network with strong weight decay and augmentation can outperform a small network with none, so tune λ, dropout rate, and early-stopping patience together on validation data. The goal is never the lowest training loss; it is the lowest error on data the model has not seen.
