FROM php:8.3-apache
RUN apt-get update && apt-get install -y --no-install-recommends \
      libpng-dev libjpeg62-turbo-dev libfreetype6-dev libicu-dev libzip-dev \
      libxml2-dev libxslt1-dev libpq-dev ghostscript unzip \
 && docker-php-ext-configure gd --with-freetype --with-jpeg \
 && docker-php-ext-install -j2 gd intl mysqli pdo_mysql pgsql pdo_pgsql soap zip exif xsl bcmath opcache \
 && rm -rf /var/lib/apt/lists/*
RUN printf '%s\n' 'memory_limit=256M' 'max_input_vars=5000' \
      'upload_max_filesize=100M' 'post_max_size=100M' > /usr/local/etc/php/conf.d/moodle.ini \
 && printf '%s\n' '<VirtualHost *:80>' '  DocumentRoot /var/www/moodle/public' \
      '  <Directory /var/www/moodle/public>' '    Options FollowSymLinks' \
      '    AllowOverride All' '    Require all granted' '  </Directory>' \
      '  ErrorLog /dev/stderr' '  CustomLog /dev/stdout combined' '</VirtualHost>' \
      > /etc/apache2/sites-available/000-default.conf \
 && a2enmod rewrite
WORKDIR /var/www/moodle
