CREATE DATABASE IF NOT EXISTS wordly CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
USE wordly;

CREATE TABLE IF NOT EXISTS users (
        id INT AUTO_INCREMENT PRIMARY KEY,
        full_name VARCHAR(80) NOT NULL,
        email VARCHAR(255) NOT NULL UNIQUE,
        password_hash VARCHAR(255) NOT NULL,
        bio VARCHAR(255) NOT NULL DEFAULT '',
        profile_image VARCHAR(255) NOT NULL DEFAULT '',
        created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
    );

CREATE TABLE IF NOT EXISTS vocabulary (
        id INT AUTO_INCREMENT PRIMARY KEY,
        user_id INT NOT NULL,
        word VARCHAR(190) NOT NULL,
        meaning TEXT NOT NULL,
        category VARCHAR(30) NOT NULL DEFAULT 'Other',
        synonyms TEXT,
        antonyms TEXT,
        example TEXT,
        status VARCHAR(20) NOT NULL DEFAULT 'Learning',
        learned_on VARCHAR(10) NOT NULL,
        created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
        UNIQUE KEY uq_user_word (user_id, word),
        FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
    );

CREATE TABLE IF NOT EXISTS passages (
        id INT AUTO_INCREMENT PRIMARY KEY,
        title VARCHAR(255) NOT NULL,
        body TEXT NOT NULL,
        level VARCHAR(20) NOT NULL,
        minutes INT NOT NULL DEFAULT 5
    );

CREATE TABLE IF NOT EXISTS questions (
        id INT AUTO_INCREMENT PRIMARY KEY,
        passage_id INT NOT NULL,
        question TEXT NOT NULL,
        option_a TEXT NOT NULL,
        option_b TEXT NOT NULL,
        option_c TEXT NOT NULL,
        option_d TEXT NOT NULL,
        correct CHAR(1) NOT NULL,
        explanation TEXT NOT NULL,
        FOREIGN KEY (passage_id) REFERENCES passages(id) ON DELETE CASCADE
    );

CREATE TABLE IF NOT EXISTS attempts (
        id INT AUTO_INCREMENT PRIMARY KEY,
        user_id INT NOT NULL,
        passage_id INT NOT NULL,
        score INT NOT NULL,
        total INT NOT NULL,
        completed_at VARCHAR(25) NOT NULL,
        UNIQUE KEY uq_user_passage (user_id, passage_id),
        FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
        FOREIGN KEY (passage_id) REFERENCES passages(id) ON DELETE CASCADE
    );

CREATE TABLE IF NOT EXISTS essays (
        id INT AUTO_INCREMENT PRIMARY KEY,
        title VARCHAR(255) NOT NULL,
        category VARCHAR(100) NOT NULL,
        level VARCHAR(20) NOT NULL,
        length VARCHAR(20) NOT NULL,
        minutes INT NOT NULL,
        body TEXT NOT NULL,
        vocab_word VARCHAR(100) NOT NULL DEFAULT '',
        vocab_meaning VARCHAR(500) NOT NULL DEFAULT ''
    );

CREATE TABLE IF NOT EXISTS essay_reads (
        id INT AUTO_INCREMENT PRIMARY KEY,
        user_id INT NOT NULL,
        essay_id INT NOT NULL,
        completed_at VARCHAR(25) NOT NULL,
        UNIQUE KEY uq_user_essay (user_id, essay_id),
        FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
        FOREIGN KEY (essay_id) REFERENCES essays(id) ON DELETE CASCADE
    );

CREATE TABLE IF NOT EXISTS favourites (
        user_id INT NOT NULL,
        essay_id INT NOT NULL,
        created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY (user_id, essay_id),
        FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
        FOREIGN KEY (essay_id) REFERENCES essays(id) ON DELETE CASCADE
    );

CREATE TABLE IF NOT EXISTS activity (
        id INT AUTO_INCREMENT PRIMARY KEY,
        user_id INT NOT NULL,
        activity_date VARCHAR(10) NOT NULL,
        vocabulary_count INT NOT NULL DEFAULT 0,
        comprehension_count INT NOT NULL DEFAULT 0,
        essay_count INT NOT NULL DEFAULT 0,
        UNIQUE KEY uq_user_date (user_id, activity_date),
        FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
    );
