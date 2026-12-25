"""Authored CS 230 demo lecture content. Consumed by scripts/build_demo_pack.py."""

L01 = {
    "num": 1,
    "file": "lecture-01-regression-and-gradient-descent.pdf",
    "short": "Regression & gradient descent",
    "title": "Regression and Gradient Descent",
    "accent": "#2743F0", "accent_ink": "#1D32B8", "accent_lite": "#A9B6FF", "soft": "#E6EAFF", "lime": "#C9F26B",
    "pages": [
        {
            "kind": "cover", "kicker": "Lecture 01 · Supervised learning",
            "title": "Regression and<br><em>Gradient Descent</em>",
            "subtitle": "How a model learns to predict a number — one step down the error surface at a time.",
            "deck": "Turn data into a hypothesis, measure how wrong it is with mean squared error, and derive the algorithm that modern networks still rely on.",
            "outline": [
                "From data to a hypothesis", "The mean squared error surface",
                "Gradient descent, step by step", "Making gradient descent behave",
            ],
        },
        {
            "kind": "topic", "tag": "Topic 1 of 4", "title": "From data to a hypothesis",
            "deck": "Supervised learning starts with examples, a parameterised model, and a way to measure error.",
            "blocks": [
                {"kind": "p", "text": "Supervised learning is the branch of machine learning that learns a mapping from inputs to outputs using labelled examples. Each example pairs a feature vector x with a target y, and the learning algorithm searches for a hypothesis h that predicts y from x as accurately as possible."},
                {"kind": "p", "text": "A <strong>hypothesis</strong> is a parameterised function that turns an input into a prediction. In linear regression the hypothesis is a straight line, or a hyperplane when there are many features: the prediction is a weighted sum of the inputs plus an intercept. The weights w and the bias b are the parameters the model is allowed to change."},
                {"kind": "definition", "text": "<strong>Linear regression</strong> is a supervised model that predicts a continuous target as a weighted sum of input features, written h(x) = w·x + b. Training chooses the weights and bias so that predictions land close to the observed targets."},
                {"kind": "formula", "expr": "h(x) = w₁x₁ + w₂x₂ + … + w<sub>d</sub>x<sub>d</sub> + b", "note": "Each weight wⱼ scales one feature, while the bias b shifts every prediction up or down."},
                {"kind": "figure", "diagram": "fit"},
                {"kind": "p", "text": "The workflow has three moving parts. First, choose a model family that maps inputs to outputs, such as a line or a neural network. Second, define a loss function that scores how badly the model is wrong. Third, optimise the parameters to reduce that loss on the training data."},
                {"kind": "bullets", "items": [
                    "<strong>Features (x):</strong> the measurable inputs, such as house size, temperature, or pixel values.",
                    "<strong>Parameters (w, b):</strong> the numbers the training algorithm tunes to fit the data.",
                    "<strong>Loss function:</strong> a single number summarising how far predictions are from their targets.",
                ]},
                {"kind": "callout", "label": "Intuition", "text": "Learning is a search. The model family defines the space of possible hypotheses, the loss defines the height of the landscape, and the optimiser decides where to walk next."},
            ],
        },
        {
            "kind": "topic", "tag": "Topic 2 of 4", "title": "The mean squared error surface",
            "deck": "A loss function turns “how wrong is the model?” into one number we can minimise.",
            "blocks": [
                {"kind": "p", "text": "To fit a regression model we need a score that is low when predictions are close to the targets and high when they are far away. The standard choice is mean squared error, which penalises large mistakes much more heavily than small ones."},
                {"kind": "definition", "text": "<strong>Mean squared error</strong> (MSE) is the average of the squared differences between predictions and targets. Squaring removes the sign of each error and makes the penalty grow quadratically with the size of the miss."},
                {"kind": "formula", "expr": "J(w, b) = (1/m) Σᵢ (h(xᵢ) − yᵢ)²", "note": "The 1/m factor averages over m training examples, so the loss does not grow simply because the dataset is larger."},
                {"kind": "p", "text": "For linear regression the MSE is a convex quadratic function of the parameters. Convex means that the straight line between any two points on the loss surface stays above the surface, so there is a single global minimum and no misleading local minima. The surface is a smooth bowl whose steepness increases the further we move from the bottom."},
                {"kind": "figure", "diagram": "contour"},
                {"kind": "p", "text": "Because the loss is differentiable, we can compute its slope with respect to every parameter. That slope tells us how a small nudge to a weight changes the error, which is exactly the information gradient descent needs to choose its next step."},
                {"kind": "callout", "label": "Caution", "text": "MSE is sensitive to outliers. One extreme target can dominate the average of squared errors and pull the fitted line toward it, so inspect the data before trusting a regression fit."},
            ],
        },
        {
            "kind": "topic", "tag": "Topic 3 of 4", "title": "Gradient descent, step by step",
            "deck": "The learning algorithm repeatedly nudges every parameter in the direction that lowers the loss.",
            "blocks": [
                {"kind": "p", "text": "Gradient descent is an iterative optimisation algorithm that minimises a differentiable loss by taking steps proportional to the negative gradient. Starting from some initial parameter values, it computes the slope of the loss on the current training batch and moves a little way downhill."},
                {"kind": "definition", "text": "<strong>Gradient descent</strong> is an iterative optimisation algorithm that updates parameters by subtracting a small multiple of the loss gradient, repeating until the loss stops improving."},
                {"kind": "formula", "expr": "θ ← θ − α ∇J(θ)", "note": "θ collects all parameters, ∇J(θ) is the gradient, and the learning rate α controls how far each step travels."},
                {"kind": "p", "text": "For linear regression with MSE, the partial derivative with respect to each weight has a clean form. The gradient is the average over training examples of the prediction error multiplied by the corresponding feature value. The bias receives the same update using an implicit feature that always equals one."},
                {"kind": "formula", "expr": "∂J/∂wⱼ = (2/m) Σᵢ (h(xᵢ) − yᵢ) xᵢⱼ", "note": "Each weight moves in proportion to how strongly its feature correlates with the remaining prediction error."},
                {"kind": "numbered", "items": [
                    "<strong>Initialise</strong> the weights and bias, often to zero or to small random values.",
                    "<strong>Predict</strong> the outputs for the current batch and evaluate the loss.",
                    "<strong>Compute</strong> the gradient, which points in the direction of steepest increase.",
                    "<strong>Update</strong> every parameter in the opposite direction, scaled by the learning rate.",
                    "<strong>Repeat</strong> until the loss plateaus or a fixed number of epochs is reached.",
                ]},
                {"kind": "callout", "label": "Intuition", "text": "The gradient points uphill, so we step the other way. When the slope flattens out, the steps shrink on their own and the parameters settle into the valley."},
            ],
        },
        {
            "kind": "topic", "tag": "Topic 4 of 4", "title": "Making gradient descent behave",
            "deck": "Learning rate, feature scaling and batching decide whether training converges smoothly or not at all.",
            "blocks": [
                {"kind": "p", "text": "The learning rate is the most important knob in gradient descent. If it is too small, training crawls and can look stuck. If it is too large, each step overshoots the valley, and the loss oscillates or diverges to infinity."},
                {"kind": "figure", "diagram": "loss"},
                {"kind": "p", "text": "Feature scaling makes the loss surface well conditioned. When one feature ranges from 0 to 1 and another from 0 to 100,000, the surface becomes a long narrow canyon and gradient descent zigzags slowly. Standardising every feature to zero mean and unit variance turns the canyon into a rounder bowl and lets a larger learning rate work."},
                {"kind": "bullets", "items": [
                    "<strong>Batch gradient descent</strong> computes the exact gradient over all m examples; it is stable but expensive on large datasets.",
                    "<strong>Stochastic gradient descent</strong> uses one example per update; it is cheap and noisy, which can help escape shallow regions.",
                    "<strong>Mini-batch gradient descent</strong> averages over 32 to 512 examples and is the default for modern training.",
                ]},
                {"kind": "callout", "label": "Caution", "text": "Always watch the training loss. A loss that climbs or turns into NaN almost always means the learning rate is too high; a loss that barely moves means it is too low or the features are unscaled."},
                {"kind": "p", "text": "Convergence is rarely exact. In practice we stop when the validation loss stops improving, when the gradient norm becomes very small, or after a fixed budget of epochs. Monitoring a held-out validation set prevents us from mistaking slow optimisation for good generalisation."},
            ],
        },
        {
            "kind": "takeaways", "tag": "Revision page", "title": "Key takeaways & practice",
            "deck": "The four ideas from this lecture, compressed into one revision page.",
            "blocks": [
                {"kind": "numbered", "items": [
                    "<strong>Hypothesis:</strong> linear regression predicts a continuous target as h(x) = w·x + b.",
                    "<strong>Loss:</strong> mean squared error averages squared residuals and forms a convex bowl for linear regression.",
                    "<strong>Update rule:</strong> θ ← θ − α∇J(θ) moves every parameter downhill.",
                    "<strong>Gradient:</strong> for MSE, each weight moves in proportion to the average error times its feature.",
                    "<strong>Learning rate:</strong> too small is slow, too large diverges; feature scaling makes the bowl rounder.",
                    "<strong>Batching:</strong> batch is exact, stochastic is cheap and noisy, and mini-batch is the practical default.",
                ]},
                {"kind": "callout", "label": "Checkpoint", "text": "<strong>Practice:</strong> (1) Derive the MSE gradient for one weight. (2) Sketch the loss curve when the learning rate is too large. (3) Explain why unscaled features slow down gradient descent. (4) Decide between batch and stochastic gradient descent for a dataset with two million rows."},
                {"kind": "callout", "label": "Tip", "text": "<strong>Exam tip:</strong> if a question asks why gradient descent works, mention differentiability, the negative gradient as the direction of steepest descent, and the learning rate as the step size."},
                {"kind": "p", "text": "<em>Next up — Lecture 02: Classification and Logistic Regression.</em>"},
            ],
        },
    ],
}

L02 = {
    "num": 2,
    "file": "lecture-02-classification-and-logistic-regression.pdf",
    "short": "Classification & logistic regression",
    "title": "Classification and Logistic Regression",
    "accent": "#E24E27", "accent_ink": "#B23A18", "accent_lite": "#FFB59E", "soft": "#FCE5DC", "lime": "#C9F26B",
    "pages": [
        {
            "kind": "cover", "kicker": "Lecture 02 · Decision boundaries",
            "title": "Classification and<br><em>Logistic Regression</em>",
            "subtitle": "From predicting numbers to choosing labels — and learning how confident a model should be.",
            "deck": "Move from regression to classification, build a probabilistic classifier with the sigmoid, generalise it to many classes with softmax, and judge it beyond raw accuracy.",
            "outline": [
                "From regression to classification", "Logistic regression and cross-entropy",
                "More than two classes: softmax", "Evaluating classifiers",
            ],
        },
        {
            "kind": "topic", "tag": "Topic 1 of 4", "title": "From regression to classification",
            "deck": "Classification predicts a discrete label; the first instinct — thresholding a regression line — breaks in instructive ways.",
            "blocks": [
                {"kind": "p", "text": "In classification the target is a category rather than a number: spam or not spam, benign or malignant, one of ten digits. A classifier is a function that assigns each input x to a predicted class, ideally with a probability attached so we know how confident it is."},
                {"kind": "definition", "text": "<strong>Classification</strong> is the supervised learning task of assigning inputs to discrete categories by learning a decision boundary from labelled examples."},
                {"kind": "figure", "diagram": "boundary"},
                {"kind": "p", "text": "A tempting shortcut is to fit ordinary linear regression to labels encoded as 0 and 1 and then threshold the prediction at 0.5. This works only sometimes. A single extreme point can drag the fitted line and flip predictions far away, and the output can fall outside the interval from zero to one, which cannot be read as a probability."},
                {"kind": "p", "text": "Instead we want a model whose output is always between 0 and 1 and whose transition from one class to the other is smooth. The decision boundary can still be linear in the features, but the probability should saturate at both ends rather than growing without bound."},
                {"kind": "callout", "label": "Intuition", "text": "A classifier answers two questions at once: which class is most likely, and how confident should we be? A probability gives us both, and a threshold turns that probability into a label."},
            ],
        },
        {
            "kind": "topic", "tag": "Topic 2 of 4", "title": "Logistic regression and cross-entropy",
            "deck": "A linear score passed through the sigmoid becomes a probability, trained by maximum likelihood.",
            "blocks": [
                {"kind": "p", "text": "Logistic regression keeps the linear score z = w·x + b but passes it through the sigmoid function, which squashes any real number into the interval between zero and one. Large positive scores approach certainty for the positive class, while large negative scores approach certainty for the negative class."},
                {"kind": "formula", "expr": "σ(z) = 1 / (1 + exp(−z))", "note": "The sigmoid maps the whole real line to probabilities between 0 and 1, with σ(0) = 0.5."},
                {"kind": "definition", "text": "<strong>Logistic regression</strong> is a linear classifier that models the probability of a positive class as the sigmoid of a weighted sum of features."},
                {"kind": "p", "text": "We fit the parameters by maximum likelihood: choose weights that make the observed labels as probable as possible under the model. Taking the negative log turns the product of probabilities into a sum, giving the cross-entropy loss. Cross-entropy is convex for logistic regression, so gradient descent finds the global minimum."},
                {"kind": "definition", "text": "<strong>Cross-entropy</strong> is the negative log-likelihood loss for classification: it measures how far the predicted probability distribution is from the true label and is convex for logistic regression."},
                {"kind": "formula", "expr": "J(w) = −(1/m) Σ [ yᵢ log ŷᵢ + (1 − yᵢ) log(1 − ŷᵢ) ]", "note": "The loss is small when the predicted probability for the true class is close to 1, and grows without bound as it approaches 0."},
                {"kind": "p", "text": "The gradient of cross-entropy has the same elegant shape as the MSE gradient for linear regression: the average of the error times the feature. This is not a coincidence; it follows from using the natural link function for the Bernoulli likelihood."},
                {"kind": "formula", "expr": "∂J/∂wⱼ = (1/m) Σ (ŷᵢ − yᵢ) xᵢⱼ", "note": "Prediction minus target: the same error signal you already know from linear regression."},
            ],
        },
        {
            "kind": "topic", "tag": "Topic 3 of 4", "title": "More than two classes: softmax",
            "deck": "Softmax turns a vector of scores into a probability distribution over K mutually exclusive classes.",
            "blocks": [
                {"kind": "p", "text": "Many problems have more than two labels. The softmax function generalises the sigmoid to K classes: it exponentiates each class score and divides by the sum of all exponentiated scores, producing K numbers that are positive and add up to one."},
                {"kind": "formula", "expr": "softmax(z)ₖ = exp(zₖ) / Σⱼ exp(zⱼ)", "note": "Exponentiating makes every score positive; dividing by the sum normalises the outputs into probabilities."},
                {"kind": "definition", "text": "<strong>Softmax regression</strong> is a multi-class linear classifier that converts K class scores into a probability distribution with the softmax function."},
                {"kind": "figure", "diagram": "bars"},
                {"kind": "p", "text": "With softmax, the cross-entropy loss for a single example is simply the negative log probability assigned to the true class. A good model gives the correct class a probability near one, so its loss approaches zero. If the weights grow too large, softmax becomes overconfident; regularisation and enough data keep its probabilities honest."},
                {"kind": "bullets", "items": [
                    "<strong>Binary case:</strong> with K = 2, softmax reduces to the sigmoid applied to the difference between the two class scores.",
                    "<strong>Prediction:</strong> choose the class with the largest probability; the full vector still tells you how uncertain the model is.",
                    "<strong>Training signal:</strong> the gradient for the true class score is ŷ − 1, and for every other class it is ŷ.",
                ]},
                {"kind": "callout", "label": "Caution", "text": "Softmax assumes the classes are mutually exclusive. If one input can carry several labels at once, use K independent sigmoids for multi-label classification instead."},
            ],
        },
        {
            "kind": "topic", "tag": "Topic 4 of 4", "title": "Evaluating classifiers",
            "deck": "Accuracy alone can flatter a model; confusion matrices and precision–recall trade-offs reveal what it really gets right.",
            "blocks": [
                {"kind": "p", "text": "Before trusting a classifier we need to measure its errors. A confusion matrix tabulates predictions against true labels with four counts for binary problems: true positives, true negatives, false positives, and false negatives. Every common metric is a ratio built from these four numbers."},
                {"kind": "p", "text": "Accuracy is the fraction of all predictions that are correct. It is misleading when classes are imbalanced: a classifier that always predicts healthy on a dataset with 99% healthy cases scores 99% accuracy while catching none of the sick patients. We therefore look at precision and recall for the class we care about."},
                {"kind": "definition", "text": "<strong>Precision</strong> is the fraction of predicted positives that are truly positive, while <strong>recall</strong> is the fraction of actual positives that the classifier finds. The F1 score is their harmonic mean."},
                {"kind": "formula", "expr": "Precision = TP / (TP + FP)      Recall = TP / (TP + FN)", "note": "F1 = 2 · Precision · Recall / (Precision + Recall) balances the two when classes are uneven."},
                {"kind": "bullets", "items": [
                    "<strong>Precision first</strong> when a false alarm is expensive, such as flagging a legitimate email as spam.",
                    "<strong>Recall first</strong> when a missed positive is expensive, such as screening for a serious disease.",
                    "<strong>ROC AUC</strong> summarises ranking quality across every threshold, while <strong>PR AUC</strong> is more informative under heavy class imbalance.",
                ]},
                {"kind": "callout", "label": "Intuition", "text": "Move the decision threshold to trade precision against recall. Raising it makes the classifier quieter and more precise; lowering it makes it bolder and more likely to catch positives."},
            ],
        },
        {
            "kind": "takeaways", "tag": "Revision page", "title": "Key takeaways & practice",
            "deck": "The four ideas from this lecture, compressed into one revision page.",
            "blocks": [
                {"kind": "numbered", "items": [
                    "<strong>Classification</strong> predicts discrete labels; thresholding linear regression is fragile because its outputs are unbounded.",
                    "<strong>Sigmoid:</strong> σ(z) = 1/(1 + e⁻ᶻ) maps any score into a probability between 0 and 1, with σ(0) = 0.5.",
                    "<strong>Logistic regression</strong> minimises cross-entropy, which is convex and whose gradient is (ŷ − y)x averaged over examples.",
                    "<strong>Softmax</strong> extends the sigmoid to K classes by exponentiating and normalising the class scores.",
                    "<strong>Precision</strong> = TP/(TP+FP) asks how often a positive prediction is right; <strong>recall</strong> = TP/(TP+FN) asks how many real positives we caught.",
                    "<strong>Evaluation:</strong> use a confusion matrix, pick precision or recall from the cost of errors, and never trust accuracy on imbalanced data.",
                ]},
                {"kind": "callout", "label": "Checkpoint", "text": "<strong>Practice:</strong> (1) Show that σ(−z) = 1 − σ(z). (2) Compute precision, recall and F1 from TP = 40, FP = 10, FN = 20, TN = 130. (3) Explain why cross-entropy is preferred over MSE for logistic regression. (4) When would you choose PR AUC over ROC AUC?"},
                {"kind": "callout", "label": "Tip", "text": "<strong>Exam tip:</strong> if an exam asks why not use MSE for classification, mention that it is non-convex in the weights and that its gradients vanish when the model is confidently wrong."},
                {"kind": "p", "text": "<em>Next up — Lecture 03: Neural Networks and Backpropagation.</em>"},
            ],
        },
    ],
}

L03 = {
    "num": 3,
    "file": "lecture-03-neural-networks-and-backpropagation.pdf",
    "short": "Neural networks & backprop",
    "title": "Neural Networks and Backpropagation",
    "accent": "#0E8F6E", "accent_ink": "#0A6B52", "accent_lite": "#93E2CB", "soft": "#DDF2EA", "lime": "#C9F26B",
    "pages": [
        {
            "kind": "cover", "kicker": "Lecture 03 · Deep learning foundations",
            "title": "Neural Networks and<br><em>Backpropagation</em>",
            "subtitle": "Stack simple units, measure the error, and let the chain rule assign credit to every weight.",
            "deck": "Build a neural network from neurons and activations, derive forward and backward propagation, then study the tricks that make deep networks trainable.",
            "outline": [
                "Neural networks and activation functions", "Forward propagation and backpropagation",
                "Training deep networks: stability", "Optimizers: beyond vanilla gradient descent",
            ],
        },
        {
            "kind": "topic", "tag": "Topic 1 of 4", "title": "Neural networks and activation functions",
            "deck": "A single neuron is a tiny linear model; stacking them with nonlinearities gives a universal function approximator.",
            "blocks": [
                {"kind": "p", "text": "An artificial neuron computes a weighted sum of its inputs, adds a bias, and passes the result through a nonlinear activation function. On its own it is just logistic regression or a linear model. The power of neural networks comes from arranging many neurons into layers and composing their outputs."},
                {"kind": "definition", "text": "<strong>Activation function</strong> is a nonlinear function applied to each neuron's weighted sum; it lets a network represent curved decision boundaries that a purely linear model cannot."},
                {"kind": "p", "text": "Without nonlinear activations, any number of stacked linear layers collapses into a single linear transformation. A hidden layer with a nonlinearity breaks that collapse, and a network with at least one hidden layer and enough units can approximate any continuous function on a bounded region to arbitrary accuracy."},
                {"kind": "bullets", "items": [
                    "<strong>ReLU</strong> returns the input if it is positive and zero otherwise; it is simple, fast, and the default for hidden layers.",
                    "<strong>Sigmoid</strong> squashes values to (0, 1) and is useful for binary output probabilities, but it saturates and kills gradients.",
                    "<strong>Tanh</strong> squashes values to (−1, 1), is zero-centred, and still saturates at both ends.",
                    "<strong>Softmax</strong> sits on the output layer to produce probabilities for mutually exclusive classes.",
                ]},
                {"kind": "figure", "diagram": "network"},
                {"kind": "p", "text": "A network's architecture is described by its depth, the number of layers, and its width, the number of units per layer. Each connection carries a learnable weight and each neuron carries a learnable bias. Training means finding values for all of these parameters that minimise a loss function such as cross-entropy."},
                {"kind": "callout", "label": "Intuition", "text": "Early layers learn simple features and later layers combine them into complex concepts. The nonlinearity is what makes that hierarchy possible."},
            ],
        },
        {
            "kind": "topic", "tag": "Topic 2 of 4", "title": "Forward propagation and backpropagation",
            "deck": "Forward pass: inputs become predictions. Backward pass: the error flows backwards to assign blame.",
            "blocks": [
                {"kind": "p", "text": "Forward propagation evaluates the network from input to output. Each layer multiplies its input by a weight matrix, adds a bias vector, and applies an activation. The final layer produces a prediction, and the loss function compares that prediction with the true target."},
                {"kind": "formula", "expr": "a(l) = σ( W(l) a(l−1) + b(l) )", "note": "Each layer takes the previous layer's activations, applies a linear map, and then a nonlinearity."},
                {"kind": "definition", "text": "<strong>Backpropagation</strong> is the algorithm that computes the gradient of the loss with respect to every weight by applying the chain rule backwards through the network's computational graph."},
                {"kind": "p", "text": "Backpropagation starts at the output with the error signal. For softmax outputs trained with cross-entropy, this is simply the predicted probability minus the one-hot target. It then works backwards layer by layer, multiplying by weight matrices and local activation derivatives to pass each error signal to the layer below."},
                {"kind": "bullets", "items": [
                    "<strong>Forward pass:</strong> store the intermediate activations so they can be reused during the backward pass.",
                    "<strong>Backward pass:</strong> compute gradients from the output layer toward the input layer, applying the chain rule at every step.",
                    "<strong>Update:</strong> use the gradients to change each weight by a small step, then repeat on the next batch.",
                ]},
                {"kind": "callout", "label": "Intuition", "text": "Think of the loss as a manager and every weight as an employee. Backpropagation delivers each weight exactly the share of blame it earned — no more, no less."},
                {"kind": "p", "text": "The cost of the backward pass is roughly the same as the forward pass, which is why deep networks are trainable at all. Frameworks such as PyTorch and TensorFlow build a computational graph during the forward pass and traverse it in reverse to evaluate the gradients automatically."},
            ],
        },
        {
            "kind": "topic", "tag": "Topic 3 of 4", "title": "Training deep networks: stability",
            "deck": "Deep stacks multiply gradients; small choices in initialisation and normalisation decide whether learning flows or vanishes.",
            "blocks": [
                {"kind": "p", "text": "A deep network is a long chain of multiplications. If each layer shrinks the gradient signal by a factor slightly below one, the gradient reaching early layers becomes vanishingly small and those layers barely learn. If each layer amplifies it slightly above one, the gradients explode and training diverges."},
                {"kind": "definition", "text": "<strong>Vanishing gradients</strong> occur when repeated multiplication by small derivatives makes early-layer gradients shrink toward zero; <strong>exploding gradients</strong> occur when the same product grows without bound."},
                {"kind": "bullets", "items": [
                    "<strong>Careful initialisation:</strong> He initialisation scales weights for ReLU layers so activations keep stable variance; Xavier initialisation does the same for tanh and sigmoid layers.",
                    "<strong>Batch normalisation:</strong> standardises each layer's pre-activations across a mini-batch, stabilising training and allowing higher learning rates.",
                    "<strong>Gradient clipping:</strong> rescales the gradient vector when its norm exceeds a threshold, preventing destructive updates.",
                    "<strong>Residual connections:</strong> add a shortcut that lets gradients bypass layers, making very deep networks trainable.",
                ]},
                {"kind": "p", "text": "Saturation is another source of vanishing gradients. Sigmoid and tanh neurons have derivatives near zero when their inputs are large in magnitude, so gradient descent stalls. ReLU avoids saturation on the positive side but can produce dead neurons that never activate; leaky ReLU keeps a small slope for negative inputs."},
                {"kind": "callout", "label": "Caution", "text": "If the loss stays flat from the first batch, suspect initialisation, saturation, or a learning rate that is far too small. If the loss jumps to NaN, suspect exploding gradients or a learning rate that is far too large."},
            ],
        },
        {
            "kind": "topic", "tag": "Topic 4 of 4", "title": "Optimizers: beyond vanilla gradient descent",
            "deck": "Momentum smooths noisy steps; RMSProp and Adam adapt the step size to every parameter.",
            "blocks": [
                {"kind": "p", "text": "Vanilla gradient descent follows the current mini-batch gradient, so noise from batching makes it zigzag. Optimisers add memory of past gradients or adapt the step size per parameter to move faster and more reliably, especially in deep networks with uneven curvature."},
                {"kind": "definition", "text": "<strong>Momentum</strong> is an optimisation method that accumulates an exponentially weighted average of past gradients and uses that velocity as the update direction, damping oscillations and accelerating along consistent directions."},
                {"kind": "formula", "expr": "v ← βv + (1 − β)∇J;      θ ← θ − αv", "note": "The velocity v remembers recent gradients; a momentum coefficient β near 0.9 is a common choice."},
                {"kind": "p", "text": "Adaptive methods go further. RMSProp divides the learning rate by a running root-mean-square of recent squared gradients, so parameters with consistently large gradients receive smaller effective steps. Adam combines momentum with RMSProp and adds bias correction for the first few steps, which makes it a strong default for deep networks."},
                {"kind": "bullets", "items": [
                    "<strong>SGD with momentum:</strong> simple, memory-efficient, and still a favourite for computer vision when tuned well.",
                    "<strong>RMSProp:</strong> adapts per-parameter step sizes using a moving average of squared gradients.",
                    "<strong>Adam:</strong> adds momentum and bias correction on top of RMSProp, and is often the fastest way to a usable model.",
                    "<strong>Learning-rate schedules:</strong> decay, step, or cosine schedules lower α over time so the optimiser can settle into a minimum.",
                ]},
                {"kind": "callout", "label": "Intuition", "text": "Momentum is a ball rolling downhill: it keeps speed through flat stretches and cancels out sideways zigzags. Adaptive methods give every parameter its own shoe size."},
            ],
        },
        {
            "kind": "takeaways", "tag": "Revision page", "title": "Key takeaways & practice",
            "deck": "The four ideas from this lecture, compressed into one revision page.",
            "blocks": [
                {"kind": "numbered", "items": [
                    "<strong>Nonlinearity is essential:</strong> without activation functions, stacked linear layers collapse into a single linear map.",
                    "<strong>Forward pass</strong> computes activations and the loss; <strong>backpropagation</strong> applies the chain rule backwards to find every gradient.",
                    "<strong>For softmax with cross-entropy</strong>, the output error signal is simply ŷ − y.",
                    "<strong>Vanishing and exploding gradients</strong> come from repeatedly multiplying derivatives; He or Xavier initialisation, normalisation, clipping and residual connections keep training stable.",
                    "<strong>Momentum</strong> accumulates velocity to damp zigzags, while <strong>RMSProp</strong> adapts per-parameter step sizes.",
                    "<strong>Adam</strong> combines momentum with RMSProp and bias correction, making it a robust default optimiser.",
                ]},
                {"kind": "callout", "label": "Checkpoint", "text": "<strong>Practice:</strong> (1) For a two-layer network, write the forward pass with ReLU hidden units and a softmax output. (2) Explain how the chain rule produces the gradient for a weight in the first layer. (3) Why do sigmoid neurons suffer from vanishing gradients? (4) Compare SGD with momentum and Adam in terms of memory and convergence speed."},
                {"kind": "callout", "label": "Tip", "text": "<strong>Exam tip:</strong> when deriving backpropagation, always state the shape of each gradient — it matches the shape of the parameter it updates."},
                {"kind": "p", "text": "<em>Next up — Lecture 04: Generalization and Regularization.</em>"},
            ],
        },
    ],
}

L04 = {
    "num": 4,
    "file": "lecture-04-generalization-and-regularization.pdf",
    "short": "Generalization & regularization",
    "title": "Generalization and Regularization",
    "accent": "#6B3FE0", "accent_ink": "#5230B0", "accent_lite": "#CFC0FF", "soft": "#ECE5FB", "lime": "#C9F26B",
    "pages": [
        {
            "kind": "cover", "kicker": "Lecture 04 · Learning that transfers",
            "title": "Generalization and<br><em>Regularization</em>",
            "subtitle": "The goal is not to memorise the training set — it is to perform well on data you have never seen.",
            "deck": "Unpack the bias–variance tradeoff, compare L1 and L2 regularization, design honest model-selection experiments, and build a practical diagnostic routine.",
            "outline": [
                "The bias–variance tradeoff", "Regularization: L1, L2 and elastic net",
                "Resampling and model selection", "Diagnosing models and practical regularization",
            ],
        },
        {
            "kind": "topic", "tag": "Topic 1 of 4", "title": "The bias–variance tradeoff",
            "deck": "Test error decomposes into bias, variance, and irreducible noise — and model complexity shifts the balance.",
            "blocks": [
                {"kind": "p", "text": "A model that fits the training data perfectly can still fail on new examples. Generalisation is the gap between training performance and performance on unseen data from the same distribution, and understanding that gap is the central concern of applied machine learning."},
                {"kind": "definition", "text": "<strong>Bias</strong> is the error caused by approximating a complicated real-world relationship with a model that is too simple; <strong>variance</strong> is the error caused by a model whose predictions change too much when trained on different samples."},
                {"kind": "figure", "diagram": "bias_variance"},
                {"kind": "p", "text": "The expected squared prediction error on a new point decomposes into the sum of squared bias, variance, and irreducible noise. Simple models such as a straight line through curved data have high bias and low variance: they consistently miss the pattern. Very flexible models such as a high-degree polynomial interpolating the training points have low bias and high variance: they chase noise and swing wildly when the data changes."},
                {"kind": "callout", "label": "Intuition", "text": "High bias is underfitting: the model is too rigid to see the pattern. High variance is overfitting: the model memorises the sample, including its noise. The sweet spot sits where total test error is lowest."},
                {"kind": "p", "text": "As model complexity increases, bias falls and variance rises. The optimal complexity is rarely the most flexible model available; it is the point where the sum of the two errors is minimised. Ensemble methods such as bagging reduce variance by averaging many high-variance models, while boosting reduces bias by adding models sequentially."},
            ],
        },
        {
            "kind": "topic", "tag": "Topic 2 of 4", "title": "Regularization: L1, L2 and elastic net",
            "deck": "Penalise large or numerous weights so the model prefers simpler explanations.",
            "blocks": [
                {"kind": "p", "text": "Regularization adds a penalty term to the loss that discourages complex solutions. Instead of minimising only the training error, the model minimises the training error plus λ times a measure of parameter size. The hyperparameter λ controls the trade-off: zero gives ordinary unregularised learning, while a very large λ forces weights toward zero and increases bias."},
                {"kind": "definition", "text": "<strong>L2 regularization</strong> (ridge) adds the sum of squared weights to the loss, shrinking all weights smoothly toward zero and spreading influence across correlated features."},
                {"kind": "formula", "expr": "J<sub>reg</sub>(w) = J(w) + λ Σⱼ wⱼ²", "note": "L2 has a smooth gradient 2λw, so weights shrink continuously but rarely reach exactly zero."},
                {"kind": "definition", "text": "<strong>L1 regularization</strong> (lasso) adds the sum of absolute weights to the loss, producing sparse solutions in which some weights become exactly zero and the model performs feature selection."},
                {"kind": "formula", "expr": "J<sub>reg</sub>(w) = J(w) + λ Σⱼ |wⱼ|", "note": "L1 has a constant gradient ±λ that can push small weights all the way to zero."},
                {"kind": "figure", "diagram": "regularization"},
                {"kind": "p", "text": "Geometrically, L2 constrains weights to a smooth ball or circle, while L1 constrains them to a diamond with sharp corners. Loss contours touch the diamond at a corner far more readily than the circle, which is why lasso sets entire weights to zero. <strong>Elastic net</strong> combines both penalties, keeping sparsity while stabilising the choice among correlated features."},
            ],
        },
        {
            "kind": "topic", "tag": "Topic 3 of 4", "title": "Resampling and model selection",
            "deck": "To choose λ or compare models honestly, simulate unseen data with validation splits and cross-validation.",
            "blocks": [
                {"kind": "p", "text": "Evaluating a model on the same data used to train it is optimistic. We need a resampling procedure that separates fitting from assessment. The simplest is a train–validation–test split: fit parameters on the training set, tune hyperparameters on the validation set, and report final performance once on the untouched test set."},
                {"kind": "p", "text": "When data are scarce, k-fold cross-validation uses every example more efficiently. It partitions the data into k folds, trains on k − 1 folds and validates on the remaining fold, then averages the k validation scores. Every point is used for validation exactly once, and the spread across folds tells us how stable the estimate is."},
                {"kind": "definition", "text": "<strong>Cross-validation</strong> is a resampling technique that repeatedly splits data into training and validation folds so that model performance is estimated on data not used to fit that model."},
                {"kind": "bullets", "items": [
                    "<strong>k = 5 or k = 10</strong> is the usual choice; larger k gives less bias but costs more compute.",
                    "<strong>Stratified k-fold</strong> preserves class proportions in each fold, which matters for imbalanced classification.",
                    "<strong>Grouped splits</strong> keep all examples from the same patient, user, or document in one fold to avoid leakage.",
                    "<strong>Time-series splits</strong> always validate on later time periods, never on the past.",
                ]},
                {"kind": "callout", "label": "Caution", "text": "Never tune hyperparameters on the test set. Every peek at test performance turns it into a validation set and makes your final estimate optimistic."},
                {"kind": "p", "text": "Model selection compares candidate pipelines by their cross-validated score. A one-standard-error rule often prefers the simpler model whose score is within one standard error of the best, trading a negligible drop in validation accuracy for a more robust hypothesis."},
            ],
        },
        {
            "kind": "topic", "tag": "Topic 4 of 4", "title": "Diagnosing models and practical regularization",
            "deck": "Read the gap between training and validation error to decide whether to add capacity, add data, or add constraints.",
            "blocks": [
                {"kind": "p", "text": "A learning curve plots training and validation error against training-set size or epochs. When both errors are high and close together, the model suffers from high bias and needs more capacity, better features, or less regularization. When training error is low but validation error is much higher, the model has high variance and needs more data, stronger regularization, or a simpler model."},
                {"kind": "figure", "diagram": "overfit"},
                {"kind": "bullets", "items": [
                    "<strong>More data</strong> is the most reliable cure for variance; augmentation and synthetic variation help when labels are expensive.",
                    "<strong>Dropout</strong> randomly disables hidden units during training, forcing the network to learn redundant representations and acting like an ensemble.",
                    "<strong>Early stopping</strong> halts training when validation loss begins to rise, limiting how far weights can specialise to the training set.",
                    "<strong>Weight decay</strong> is L2 regularization applied to network weights, usually excluding biases and normalisation parameters.",
                ]},
                {"kind": "definition", "text": "<strong>Dropout</strong> is a regularization technique that randomly zeroes a fraction of neuron activations on each training step, reducing co-adaptation and approximating an ensemble of thinned networks."},
                {"kind": "p", "text": "Regularization is not free. Too much of it produces a model that underfits both training and validation data. The practical recipe is to start with a modest baseline, inspect learning curves, and then adjust one lever at a time: capacity, data, penalty strength, or training duration."},
                {"kind": "callout", "label": "Intuition", "text": "Diagnose before you prescribe. A gap screams overfitting, so regularise; no gap and bad scores whisper underfitting, so give the model more room to learn."},
            ],
        },
        {
            "kind": "takeaways", "tag": "Revision page", "title": "Key takeaways & practice",
            "deck": "The four ideas from this lecture, compressed into one revision page.",
            "blocks": [
                {"kind": "numbered", "items": [
                    "<strong>Generalisation error</strong> = bias² + variance + irreducible noise; simple models have high bias, flexible models have high variance.",
                    "<strong>Underfitting</strong> shows high training and validation error; <strong>overfitting</strong> shows low training error with a large validation gap.",
                    "<strong>L2 regularization</strong> shrinks weights smoothly; <strong>L1 regularization</strong> drives some weights exactly to zero and selects features.",
                    "<strong>Elastic net</strong> blends L1 and L2 to keep sparsity while handling correlated features.",
                    "<strong>Cross-validation</strong> estimates out-of-sample performance honestly; tune hyperparameters on validation folds and keep the test set untouched.",
                    "<strong>Practical cures:</strong> more data, dropout, early stopping and weight decay fight variance; more capacity and less penalty fight bias.",
                ]},
                {"kind": "callout", "label": "Checkpoint", "text": "<strong>Practice:</strong> (1) Sketch training and validation error curves for an overfit model and for an underfit model. (2) Explain geometrically why L1 produces sparse weights while L2 does not. (3) Why is stratified k-fold preferable for a dataset with 5% positives? (4) Your network gets 99% training accuracy and 71% validation accuracy — list three concrete fixes."},
                {"kind": "callout", "label": "Tip", "text": "<strong>Exam tip:</strong> a strong answer always names the trade-off: regularization lowers variance at the cost of slightly higher bias, and the goal is lower total test error, not lower training loss."},
                {"kind": "p", "text": "<em>Next — Section 5 study notes: Optimization pitfalls and exam traps.</em>"},
            ],
        },
    ],
}

NOTES_MD = r"""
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
"""

LECTURES = [L01, L02, L03, L04]
