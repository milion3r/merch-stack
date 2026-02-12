"""
Example 3: ML Model Training & Evaluation Pipeline
Demonstrates: data preprocessing, model training, evaluation, versioning
"""

import numpy as np
import pandas as pd
from datetime import datetime
from prefect import flow, task
from prefect.logging import get_run_logger
from prefect.schedules import Cron
from typing import Tuple, Dict
from sklearn.model_selection import train_test_split
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import accuracy_score, classification_report
import joblib


@task
def load_training_data(filepath: str = "./data/training_data.csv") -> pd.DataFrame:
    """
    Load training data from CSV.
    
    Args:
        filepath: Path to CSV file
    
    Returns:
        Raw DataFrame
    """
    logger = get_run_logger()
    logger.info(f"Loading data from {filepath}")
    
    df = pd.read_csv(filepath)
    logger.info(f"Loaded {len(df)} records with {len(df.columns)} columns")
    
    return df


@task
def preprocess_data(df: pd.DataFrame) -> Tuple[np.ndarray, np.ndarray]:
    """
    Preprocess and split data.
    
    Args:
        df: Raw DataFrame
    
    Returns:
        Tuple of (X, y) arrays
    """
    logger = get_run_logger()
    
    # Handle missing values
    df = df.dropna()
    logger.info(f"After dropping NA: {len(df)} records")
    
    # Separate features and target
    X = df.drop('target', axis=1).values
    y = df['target'].values
    
    logger.info(f"Features shape: {X.shape}, Target shape: {y.shape}")
    
    return X, y


@task
def split_dataset(
    X: np.ndarray,
    y: np.ndarray,
    test_size: float = 0.2,
    random_state: int = 42
) -> Dict[str, np.ndarray]:
    """
    Split dataset into train and test sets.
    
    Args:
        X: Feature matrix
        y: Target vector
        test_size: Proportion for test set
        random_state: Random seed
    
    Returns:
        Dictionary with train/test splits
    """
    logger = get_run_logger()
    
    X_train, X_test, y_train, y_test = train_test_split(
        X, y, test_size=test_size, random_state=random_state
    )
    
    logger.info(f"Train set: {len(X_train)} samples, Test set: {len(X_test)} samples")
    
    return {
        'X_train': X_train,
        'X_test': X_test,
        'y_train': y_train,
        'y_test': y_test
    }


@task
def train_model(
    X_train: np.ndarray,
    y_train: np.ndarray,
    n_estimators: int = 100,
    max_depth: int = 10
) -> RandomForestClassifier:
    """
    Train Random Forest model.
    
    Args:
        X_train: Training features
        y_train: Training targets
        n_estimators: Number of trees
        max_depth: Maximum tree depth
    
    Returns:
        Trained model
    """
    logger = get_run_logger()
    logger.info(f"Training model with n_estimators={n_estimators}, max_depth={max_depth}")
    
    model = RandomForestClassifier(
        n_estimators=n_estimators,
        max_depth=max_depth,
        random_state=42,
        n_jobs=-1
    )
    
    model.fit(X_train, y_train)
    logger.info("Model training complete")
    
    return model


@task
def evaluate_model(
    model: RandomForestClassifier,
    X_test: np.ndarray,
    y_test: np.ndarray
) -> Dict:
    """
    Evaluate model on test set.
    
    Args:
        model: Trained model
        X_test: Test features
        y_test: Test targets
    
    Returns:
        Evaluation metrics
    """
    logger = get_run_logger()
    
    # Predictions
    y_pred = model.predict(X_test)
    
    # Metrics
    accuracy = accuracy_score(y_test, y_pred)
    report = classification_report(y_test, y_pred, output_dict=True)
    
    metrics = {
        'accuracy': accuracy,
        'precision': report['weighted avg']['precision'],
        'recall': report['weighted avg']['recall'],
        'f1_score': report['weighted avg']['f1-score'],
        'timestamp': datetime.now().isoformat()
    }
    
    logger.info(f"Model Accuracy: {accuracy:.4f}")
    logger.info(f"F1 Score: {metrics['f1_score']:.4f}")
    
    return metrics


@task
def save_model(model: RandomForestClassifier, metrics: Dict, model_dir: str = "./models"):
    """
    Save model with versioning.
    
    Args:
        model: Trained model
        metrics: Evaluation metrics
        model_dir: Directory to save model
    """
    import os
    import json
    
    logger = get_run_logger()
    os.makedirs(model_dir, exist_ok=True)
    
    # Versioned model filename
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    accuracy = metrics['accuracy']
    model_path = f"{model_dir}/model_{timestamp}_acc{accuracy:.4f}.pkl"
    
    # Save model
    joblib.dump(model, model_path)
    logger.info(f"Saved model to {model_path}")
    
    # Save metrics
    metrics_path = f"{model_dir}/metrics_{timestamp}.json"
    with open(metrics_path, 'w') as f:
        json.dump(metrics, f, indent=2)
    logger.info(f"Saved metrics to {metrics_path}")
    
    # Update 'latest' symlink
    latest_path = f"{model_dir}/model_latest.pkl"
    if os.path.exists(latest_path):
        os.remove(latest_path)
    os.symlink(os.path.basename(model_path), latest_path)


@task
def compare_with_baseline(current_metrics: Dict, baseline_accuracy: float = 0.85) -> bool:
    """
    Check if model meets baseline performance.
    
    Args:
        current_metrics: Current model metrics
        baseline_accuracy: Minimum required accuracy
    
    Returns:
        True if passes baseline
    """
    logger = get_run_logger()
    
    current_accuracy = current_metrics['accuracy']
    passed = current_accuracy >= baseline_accuracy
    
    if passed:
        logger.info(f"✅ Model passed baseline: {current_accuracy:.4f} >= {baseline_accuracy:.4f}")
    else:
        logger.warning(f"❌ Model failed baseline: {current_accuracy:.4f} < {baseline_accuracy:.4f}")
    
    return passed


@flow(name="ml-training-pipeline", log_prints=True)
def ml_training_pipeline(
    data_path: str = "./data/training_data.csv",
    n_estimators: int = 100,
    max_depth: int = 10,
    baseline_accuracy: float = 0.85
):
    """
    Complete ML training, evaluation, and deployment pipeline.
    
    Args:
        data_path: Path to training data
        n_estimators: Number of trees in Random Forest
        max_depth: Maximum tree depth
        baseline_accuracy: Minimum accuracy threshold
    """
    print("Starting ML training pipeline")
    
    # Load data
    df = load_training_data(data_path)
    
    # Preprocess
    X, y = preprocess_data(df)
    
    # Split dataset
    splits = split_dataset(X, y)
    
    # Train model
    model = train_model(
        splits['X_train'],
        splits['y_train'],
        n_estimators=n_estimators,
        max_depth=max_depth
    )
    
    # Evaluate
    metrics = evaluate_model(model, splits['X_test'], splits['y_test'])
    
    # Check baseline
    passed_baseline = compare_with_baseline(metrics, baseline_accuracy)
    
    if passed_baseline:
        # Save model
        save_model(model, metrics)
        print(f"✅ Model deployed with accuracy: {metrics['accuracy']:.4f}")
    else:
        print(f"❌ Model NOT deployed (below baseline)")
    
    return metrics


if __name__ == "__main__":
    # Local testing
    # ml_training_pipeline()
    
    # Deploy with weekly retraining
    ml_training_pipeline.serve(
        name="weekly-model-retraining",
        schedules=[
            Cron("0 3 * * 0", timezone="UTC")  # Sunday 3:00 AM
        ],
        parameters={
            "n_estimators": 200,
            "max_depth": 15
        }
    )
